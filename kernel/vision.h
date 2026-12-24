/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Included in nct6683.c. Only the owning driver may use EC port 1. */
#include <linux/dmi.h>

#define VISION_PAGE  0x0d
#define VISION_INDEX 0x06

static int vision_customer_id = -1;
module_param(vision_customer_id, int, 0444);

static bool vision_probe(struct nct6683_data *data)
{
	if (data->kind != nct6687 || data->addr != 0xa24 ||
	    !dmi_match(DMI_BOARD_NAME, "MS-B921") ||
	    !dmi_match(DMI_PRODUCT_NAME, "MEG Z890 Vision X AI 2nd (MS-B921)"))
		return false;

	vision_customer_id = data->customer_id;
	/* Upstream MSI customer IDs plus 0x29e observed on MS-B921. */
	switch (data->customer_id) {
	case 0x200:
	case 0x201:
	case 0x207:
	case 0x20d:
	case 0x29e:
		return true;
	default:
		return false;
	}
}

#if defined(MSI_VISION_FANS) && MSI_VISION_FANS
static unsigned int vision_fan_mask;
module_param(vision_fan_mask, uint, 0444);

static void vision_setup_fans(struct nct6683_data *data)
{
	struct nct6687dr_curve curve;
	u16 candidates;
	int channel;

	if (data->customer_id != 0x29e || !vision_probe(data))
		return;

	candidates = data->have_fan & (data->have_pwm | GENMASK(15, 10)) &
		     NCT6687DR_FAN_CTRL_MASK & ~BIT(1);
	for (channel = 0; channel < NCT6683_NUM_REG_FAN; channel++) {
		if (!(candidates & BIT(channel)) ||
		    !nct6687dr_curve_read(data, channel, &curve) ||
		    !nct6687dr_curve_valid(&curve) ||
		    !curve.temp[NCT6687DR_CURVE_POINTS - 1] ||
		    !curve.pwm[NCT6687DR_CURVE_POINTS - 1])
			continue;
		data->have_fan_ctrl |= BIT(channel);
		data->have_curve |= BIT(channel);
		data->have_pwm |= BIT(channel);
	}
	vision_fan_mask = data->have_fan_ctrl;
}
#endif

/* The regular hwmon routines leave the previous page selected. Release it
 * under their lock, check both selectors before accessing data, and leave
 * the port idle as CC_Engine does. Never expose arbitrary EC addresses.
 */
static int vision_transfer(struct nct6683_data *data, int value)
{
	unsigned short port = data->addr;
	int ret = -EIO;

	lockdep_assert_held(&data->update_lock);
	outb_p(0xff, port + EC_PAGE_REG);
	if (inb_p(port + EC_PAGE_REG) != 0xff)
		return -EBUSY;
	outb_p(VISION_PAGE, port + EC_PAGE_REG);
	if (inb_p(port + EC_PAGE_REG) != VISION_PAGE)
		goto release;
	outb_p(VISION_INDEX, port + EC_INDEX_REG);
	if (inb_p(port + EC_INDEX_REG) != VISION_INDEX)
		goto release;
	if (value >= 0)
		outb_p(value, port + EC_DATA_REG);
	ret = inb_p(port + EC_DATA_REG);
release:
	outb_p(0xff, port + EC_PAGE_REG);
	return ret;
}

static ssize_t msi_vision_brightness_show(struct device *dev,
					 struct device_attribute *attr, char *buf)
{
	struct nct6683_data *data = dev_get_drvdata(dev);
	int raw;

	mutex_lock(&data->update_lock);
	raw = vision_transfer(data, -1);
	mutex_unlock(&data->update_lock);
	if (raw < 0)
		return raw;
	return sysfs_emit(buf, "%d\n", raw);
}

static ssize_t msi_vision_brightness_store(struct device *dev,
					  struct device_attribute *attr,
					  const char *buf, size_t count)
{
	struct nct6683_data *data = dev_get_drvdata(dev);
	u8 raw;
	int ret;

	ret = kstrtou8(buf, 10, &raw);
	if (ret)
		return ret;
	mutex_lock(&data->update_lock);
	ret = vision_transfer(data, raw);
	if (ret >= 0) {
		msleep(10);
		ret = vision_transfer(data, -1);
	}
	mutex_unlock(&data->update_lock);
	if (ret < 0)
		return ret;
	if (ret != raw)
		return -EIO;
	return count;
}
static DEVICE_ATTR_RW(msi_vision_brightness);

static struct attribute *vision_attrs[] = {
	&dev_attr_msi_vision_brightness.attr,
	NULL
};
static const struct attribute_group vision_group = {
	.attrs = vision_attrs,
};
