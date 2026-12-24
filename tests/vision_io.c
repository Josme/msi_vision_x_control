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
};
struct device { struct nct6683_data *data; };
struct attribute { int unused; };
struct device_attribute { struct attribute attr; };
struct attribute_group { struct attribute **attrs; };
#define DEVICE_ATTR_RW(name) struct device_attribute dev_attr_##name
#define module_param(name, type, mode) _Static_assert((mode) == 0444, "read-only")
#define dev_get_drvdata(dev) ((dev)->data)
#define mutex_lock(p) assert(++*(p) == 1)
#define mutex_unlock(p) assert(--*(p) == 0)
#define lockdep_assert_held(p) assert(*(p) == 1)
#define sysfs_emit sprintf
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
#define NCT6687DR_FAN_CTRL_MASK (BIT(0) | BIT(1) | GENMASK(15, 10))
struct nct6687dr_curve { u8 temp[7], pwm[7]; };
static unsigned int curve_reads;
static bool nct6687dr_curve_read(struct nct6683_data *data, int channel,
                                struct nct6687dr_curve *curve)
{
    curve_reads |= BIT(channel);
    curve->temp[6] = channel == 14 ? 0 : 90;
    curve->pwm[6] = channel == 12 ? 0 : 255;
    curve->temp[0] = channel == 11 ? 100 : 30;
    return channel != 10;
}
static bool nct6687dr_curve_valid(const struct nct6687dr_curve *curve)
{
    return curve->temp[0] <= curve->temp[6];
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
    assert(data.have_fan_ctrl == vision_fan_mask);
    assert(data.have_curve == vision_fan_mask);
    assert(data.have_pwm == (0x0f | BIT(13) | BIT(15)) && !writes);
}

int main(void)
{
    struct nct6683_data data = {nct6687, 0xa24, 0x20d, 0};
    struct device dev = {&data};
    char buf[8];
    test_fan_channels();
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

