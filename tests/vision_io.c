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
enum { nct6687, DMI_BOARD_NAME, DMI_PRODUCT_NAME };
enum { EC_PAGE_REG, EC_INDEX_REG, EC_DATA_REG };
struct nct6683_data { int kind, addr, customer_id, update_lock; };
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
#include "../kernel/vision.h"

int main(void)
{
    struct nct6683_data data = {nct6687, 0xa24, 0x20d, 0};
    struct device dev = {&data};
    char buf[8];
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

