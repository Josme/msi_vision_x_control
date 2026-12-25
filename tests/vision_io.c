/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Userspace harness. All port accesses are simulated, no privileges needed. */
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>

typedef unsigned char u8;
typedef unsigned short u16;
enum { nct6687, DMI_BOARD_NAME, DMI_PRODUCT_NAME };
enum { EC_PAGE_REG, EC_INDEX_REG, EC_DATA_REG };
struct nct6683_data {
    int kind, addr, customer_id, update_lock;
    u16 have_fan, have_pwm, have_fan_ctrl, have_curve;
    u16 pwm_manual;
    u8 pwm_cmd[16];
};
struct device { struct nct6683_data *data; };
struct attribute { int unused; };
struct device_attribute { struct attribute attr; };
struct attribute_group { struct attribute **attrs; };
#define DEVICE_ATTR_RW(name) struct device_attribute dev_attr_##name
#define DEVICE_ATTR_RO(name) struct device_attribute dev_attr_##name
#define module_param(name, type, mode) _Static_assert((mode) == 0444, "read-only")
#define dev_get_drvdata(dev) ((dev)->data)
#define mutex_lock(p) assert(++*(p) == 1)
#define mutex_unlock(p) assert(--*(p) == 0)
#define lockdep_assert_held(p) assert(*(p) == 1)
#define sysfs_emit sprintf
#define sysfs_emit_at(buf, offset, ...) sprintf((buf) + (offset), __VA_ARGS__)
#define kstrtou8(buf, base, out) (strtoul(buf, NULL, base) > 255 ? -ERANGE : (*(out) = atoi(buf), 0))

static int writes, fail_port, wrong_readback;
static u8 regs[] = {0xff, 0, 221};
static bool dmi_match(int field, const char *name)
{
    return !strcmp(name, field == DMI_BOARD_NAME ? "MS-B921" : "MEG Z890 Vision X AI 2nd (MS-B921)");
}
static void outb_p(u8 value, int port)
{
    assert(port >= 0xa24 && port <= 0xa26);
    if (port == 0xa26) {
        assert(regs[0] == 0xd && regs[1] == 6);
        writes++;
    }
    regs[port - 0xa24] = value;
}
static int inb_p(int port)
{
    assert(port >= 0xa24 && port <= 0xa26);
    return port == fail_port ? 0 : regs[port - 0xa24];
}
static void msleep(int delay)
{
    assert(delay == 10 && regs[0] == 0xff);
    if (wrong_readback)
        regs[2]++;
}

#define MSI_VISION_FANS 1
#define BIT(index) (1U << (index))
#define GENMASK(high, low) (BIT((high) + 1) - BIT(low))
#define NCT6683_NUM_REG_FAN 16
#define NCT6687DR_CURVE_POINTS 7
#define NCT6687DR_CURVE_MODE_PWM 0x40
#define NCT6687DR_CURVE_TEMP_MAX 127
#define NCT6687DR_FAN_CTRL_MASK (BIT(0) | BIT(1) | GENMASK(15, 10))
#define NCT6687DR_REG_FAN_ENGINE_STS 0xcf8
#define NCT6687DR_FAN_ENGINE_PHASE BIT(3)
#define NCT6687DR_FAN_ENGINE_INVALID BIT(4)
#define NCT6687DR_FAN_ENGINE_CHECK_DONE BIT(5)
#define NCT6687DR_FAN_ENGINE_LOCK BIT(6)
#define NCT6683_REG_PWM(channel) (0x160 + (channel))
#define NCT6683_REG_FAN_RPM(channel) (0x140 + (channel) * 2)
#define NCT6687DR_REG_CURVE_TEMP(channel, point) (0xb00 + (channel) * 24 + (point))
#define NCT6687DR_REG_CURVE_OUT_HI(channel, point) (0xb07 + (channel) * 24 + (point) * 2)
static unsigned int curve_reads;
static u8 sample_engine = 0x64;
static u16 pump_rpm = 3183;
static u8 pump_duty = 255;
static enum { PWM_CURVES, UNKNOWN_CURVES, MIXED_CURVES, RPM_CURVES } sample;
static const u8 sample_temp[] = {45, 65, 75, 85, 95, 96, 97};
static const u8 pump_temp[] = {35, 40, 70, 90, 100, 100, 100};
static u16 sample_output[16][7] = {
    [0]  = {600, 1600, 1700, 2000, 3000, 3050, 3100},
    [1]  = {5000, 5000, 5000, 5000, 5000, 5000, 5000},
    [13] = {600, 1000, 1050, 1100, 2000, 2050, 2100},
    [14] = {600, 1000, 1050, 1100, 1150, 1200, 1250},
    [15] = {600, 1600, 1700, 1750, 2000, 2050, 2100},
};
static u16 nct6687dr_curve_mode_reg(int channel)
{
    assert(channel == 0 || channel == 1 || (channel >= 10 && channel < 16));
    curve_reads |= BIT(channel);
    return channel < 8 ? 0xa08 + channel : 0x240 + channel - 10;
}
static u16 nct6683_read(struct nct6683_data *data, u16 reg)
{
    assert(data->update_lock);
    if (reg == NCT6687DR_REG_FAN_ENGINE_STS)
        return sample == RPM_CURVES ? sample_engine : 0x60;
    if (reg == NCT6683_REG_PWM(1))
        return pump_duty;
    if (reg == 0xa08 || reg == 0xa09 || (reg >= 0x240 && reg <= 0x245)) {
        if (sample == RPM_CURVES)
            return 0xc0;
        if (sample == UNKNOWN_CURVES || reg == 0x240)
            return 0x20;
        if (sample == MIXED_CURVES && reg != 0xa08 && reg != 0x243)
            return 0x20;
        return 0x40;
    }
    assert(reg >= 0xb00 && (reg - 0xb00) % 24 < 7);
    if (sample == RPM_CURVES && (reg - 0xb00) / 24 == 1)
        return pump_temp[(reg - 0xb00) % 24];
    if (sample == RPM_CURVES)
        return sample_temp[(reg - 0xb00) % 24];
    if (sample == PWM_CURVES && (reg - 0xb00) / 24 == 14)
        return 0;
    if (sample == PWM_CURVES && reg == NCT6687DR_REG_CURVE_TEMP(11, 0))
        return 100;
    return 30 + (reg - 0xb00) % 24;
}
static u16 nct6683_read16(struct nct6683_data *data, u16 reg)
{
    int channel = (reg - 0xb07) / 24;
    if (reg == NCT6683_REG_FAN_RPM(1)) {
        assert(data->update_lock);
        return pump_rpm;
    }
    assert(data->update_lock && reg >= 0xb07 && (reg - 0xb07) % 24 <= 12);
    if (sample == RPM_CURVES)
        return sample_output[channel][(reg - 0xb07) % 24 / 2];
    if (sample == PWM_CURVES && channel == 12)
        return 0;
    if (sample == PWM_CURVES || channel == 13)
        return 60 + (reg - 0xb07) % 24;
    return 300 + (reg - 0xb07) % 24;
}
static bool pump_manual, pump_reject;
static int pump_transactions;
static bool nct6683_pwm_manual(struct nct6683_data *data, int channel)
{
    assert(data->update_lock && channel == 1);
    return pump_manual;
}
static int nct6683_fan_ctrl_update(struct nct6683_data *data, int channel,
                                   bool manual, int cmd)
{
    assert(data->update_lock && channel == 1 && cmd == (manual ? 255 : -1));
    pump_transactions++;
    pump_manual = manual;
    return manual && pump_reject ? -EIO : 0;
}
#include "../kernel/vision.h"

static void test_fan_channels(void)
{
    struct nct6683_data data = {
        .kind = nct6687, .addr = 0xa24, .customer_id = 0x29f,
        .have_fan = 0xffff, .have_pwm = 0x0f,
    };
    vision_setup_fans(&data);
    assert(!curve_reads && !data.have_fan_ctrl);
    data.customer_id = 0x29e;
    data.addr = 0xa20;
    vision_setup_fans(&data);
    assert(!curve_reads && !data.have_fan_ctrl);
    data.addr = 0xa24;
    vision_setup_fans(&data);
    assert(curve_reads == (BIT(0) | GENMASK(15, 10)));
    assert(vision_fan_mask == (BIT(0) | BIT(13) | BIT(15)));
    assert(!strcmp(vision_fan_rejection[10], "mode"));
    assert(!strcmp(vision_fan_rejection[11], "invalid"));
    assert(!strcmp(vision_fan_rejection[12], "zero-output"));
    assert(!vision_fan_rejection[13]);
    assert(!strcmp(vision_fan_rejection[14], "zero-temp"));
    assert(data.have_fan_ctrl == vision_fan_mask);
    assert(data.have_curve == vision_fan_mask);
    assert(data.have_pwm == (0x0f | BIT(13) | BIT(15)) && !writes);
}

static void test_ms_b921_read_only(void)
{
    struct nct6683_data data = {
        .kind = nct6687, .addr = 0xa24, .customer_id = 0x29e,
        .have_fan = 0xe00f, .have_pwm = 0x0f,
    };
    struct device dev = {&data};
    char buf[4096];
    curve_reads = 0;
    sample = UNKNOWN_CURVES;
    vision_setup_fans(&data);
    assert(curve_reads == 0xe001);
    assert(!vision_fan_mask && !data.have_fan_ctrl && !data.have_curve);
    sample = MIXED_CURVES;
    assert(msi_vision_fan_diag_show(&dev, NULL, buf) > 0);
    assert(strstr(buf, "candidates=0xe001 enabled=0x0000 engine=0x60\n"));
    assert(strstr(buf, "fan1 probe=mode mode=0x40 points=30:300,31:302"));
    assert(strstr(buf, "36:312 now=wide\n"));
    assert(strstr(buf, "36:72 now=ok\n"));
    assert(strstr(buf, "fan16 probe=mode mode=0x20"));
    assert(strstr(buf, "36:312 now=mode\n"));
    assert(!strstr(buf, "fan2 ") && !strstr(buf, "fan3 "));
    assert(!data.update_lock && !data.have_fan_ctrl && !data.have_curve);
    data.customer_id = 0x29f;
    assert(msi_vision_fan_diag_show(&dev, NULL, buf) == -ENODATA);
    assert(data.have_pwm == 0x0f && !writes);
    sample = PWM_CURVES;
}

static void test_ms_b921_pump(void)
{
    const struct nct6683_data initial = {
        .kind = nct6687, .addr = 0xa24, .customer_id = 0x29e,
        .have_fan = 0xe00f, .have_pwm = 0x0f,
    };
    struct nct6683_data data = initial;
    struct device dev = {&data};
    char buf[4096];
    sample = RPM_CURVES;
    sample_engine = 0x60;
    vision_setup_fans(&data);
    assert(vision_fan_mask == 0xe001);
    assert(vision_pump_set_mode(&data, true) == -EOPNOTSUPP);
    vision_pump = true;
    data = initial;
    vision_setup_fans(&data);
    assert(vision_fan_mask == 0xe003 && data.have_fan_ctrl == 0xe003);
    assert(!data.have_curve && !writes && !pump_transactions);
    assert(!vision_pump_set_mode(&data, true));
    assert(pump_manual && data.pwm_manual == BIT(1) && data.pwm_cmd[1] == 255);
    pump_rpm = 3174;
    assert(msi_vision_fan_diag_show(&dev, NULL, buf) > 0);
    assert(strstr(buf, "fan2 probe=ok mode=0xc0 points=35:5000,40:5000,70:5000,"
                       "90:5000,100:5000,100:5000,100:5000 now=ok\n"));
    assert(vision_pump_set_mode(&data, true) == -EBUSY);
    pump_rpm = 0;
    assert(!vision_pump_set_mode(&data, false));
    assert(!pump_manual && !data.pwm_manual && pump_transactions == 2);
    assert(vision_pump_set_mode(&data, true) == -EBUSY);
    pump_rpm = 3183;
    pump_duty = 254;
    assert(vision_pump_set_mode(&data, true) == -EBUSY);
    assert(pump_transactions == 2);
    pump_duty = 255;
    pump_reject = true;
    assert(vision_pump_set_mode(&data, true) == -EIO);
    assert(!pump_manual && !data.pwm_manual && pump_transactions == 4);
    pump_reject = false;
    data = initial;
    pump_rpm = 0;
    vision_setup_fans(&data);
    assert(vision_fan_mask == 0xe001);
    pump_rpm = 3183;
    data = initial;
    pump_duty = 0;
    vision_setup_fans(&data);
    assert(vision_fan_mask == 0xe001);
    pump_duty = 255;
    data = initial;
    sample_output[1][4] = 0xffff;
    vision_setup_fans(&data);
    assert(vision_fan_mask == 0xe001);
    sample_output[1][4] = 5000;
    data = initial;
    sample_engine = 0x74;
    vision_setup_fans(&data);
    assert(!vision_fan_mask && !data.update_lock && !writes);
    sample_engine = 0x64;
    vision_pump = false;
}

static void test_ms_b921_speed_curves(void)
{
    const struct nct6683_data initial = {
        .kind = nct6687, .addr = 0xa24, .customer_id = 0x29e,
        .have_fan = 0xe00f, .have_pwm = 0x0f,
    };
    struct nct6683_data data = initial;
    struct device dev = {&data};
    char buf[4096];
    sample = RPM_CURVES;
    vision_setup_fans(&data);
    assert(vision_fan_mask == 0xe001 && data.have_fan_ctrl == 0xe001);
    assert(!data.have_curve && data.have_pwm == 0xe00f);
    assert(msi_vision_fan_diag_show(&dev, NULL, buf) > 0);
    assert(strstr(buf, "fan1 probe=ok mode=0xc0 points=45:600,65:1600"));
    assert(strstr(buf, "97:3100 now=ok"));
    assert(!strstr(buf, "fan2 ") && !data.update_lock && !writes);

    const u8 bad_states[] = {0x00, 0x20, 0x40, 0x6c, 0x74, 0xff};
    for (size_t index = 0; index < sizeof(bad_states); index++) {
        data = initial;
        sample_engine = bad_states[index];
        vision_setup_fans(&data);
        assert(!vision_fan_mask && !data.have_fan_ctrl && !data.have_curve);
        assert(!strcmp(vision_fan_rejection[0], "engine"));
    }
    data = initial;
    sample_engine = 0x64;
    sample_output[0][2] = 1500;
    sample_output[13][6] = 0xffff;
    sample_output[14][0] = 0;
    vision_setup_fans(&data);
    assert(vision_fan_mask == BIT(15) && data.have_fan_ctrl == BIT(15));
    assert(!strcmp(vision_fan_rejection[0], "invalid"));
    assert(!strcmp(vision_fan_rejection[13], "rpm-range"));
    assert(!strcmp(vision_fan_rejection[14], "rpm-range"));
    assert(data.have_pwm == 0x800f && !data.have_curve && !writes);
    sample = PWM_CURVES;
}

int main(void)
{
    struct nct6683_data data = {nct6687, 0xa24, 0x20d, 0};
    struct device dev = {&data};
    char buf[8];
    test_fan_channels();
    test_ms_b921_read_only();
    test_ms_b921_pump();
    test_ms_b921_speed_curves();
    assert(vision_probe(&data) && vision_customer_id == 0x20d);
    data.customer_id = 0x805;
    assert(!vision_probe(&data) && vision_customer_id == 0x805);
    data.customer_id = 0x29e;
    data.addr = 0xa20;
    assert(!vision_probe(&data) && vision_customer_id == 0x805);
    data.addr = 0xa24;
    data.customer_id = 0x29f;
    assert(!vision_probe(&data) && vision_customer_id == 0x29f);
    data.customer_id = 0x201;
    assert(vision_probe(&data) && vision_customer_id == 0x201);
    data.customer_id = 0x29e;
    assert(vision_probe(&data) && vision_customer_id == 0x29e && !writes);
    assert(msi_vision_brightness_show(&dev, NULL, buf) == 4 && !strcmp(buf, "221\n"));
    assert(msi_vision_brightness_store(&dev, NULL, "256", 3) == -ERANGE);
    for (fail_port = 0xa24; fail_port <= 0xa25; fail_port++)
        assert(msi_vision_brightness_store(&dev, NULL, "0", 1) < 0);
    assert(!writes && regs[0] == 0xff && !data.update_lock);
    fail_port = 0;
    assert(msi_vision_brightness_store(&dev, NULL, "0", 1) == 1 && regs[2] == 0);
    assert(msi_vision_brightness_store(&dev, NULL, "221", 3) == 3 && regs[2] == 221);
    wrong_readback = 1;
    assert(msi_vision_brightness_store(&dev, NULL, "87", 2) == -EIO);
    assert(writes == 3 && regs[0] == 0xff && !data.update_lock);
    puts("MS-B921 EC mock I/O checks passed");
    return 0;
}

