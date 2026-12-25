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
#define VISION_CURVE_MODE_RPM 0xc0
#define VISION_RPM_MIN 256
#define VISION_RPM_MAX 10000

struct vision_fan_curve {
	u8 mode;
	u8 temp[NCT6687DR_CURVE_POINTS];
	u16 output[NCT6687DR_CURVE_POINTS];
};

static unsigned int vision_fan_mask;
module_param(vision_fan_mask, uint, 0444);
#if defined(MSI_VISION_PUMP) && MSI_VISION_PUMP
static bool vision_pump = true;
#else
static bool vision_pump;
#endif
module_param(vision_pump, bool, 0444);
static const char *vision_fan_rejection[NCT6683_NUM_REG_FAN];

static bool vision_pump_channel(struct nct6683_data *data, int channel)
{
	return data->customer_id == 0x29e && channel == 1;
}

static u16 vision_fan_candidates(struct nct6683_data *data)
{
	u16 mask = data->have_fan & (data->have_pwm | GENMASK(15, 10)) &
		   NCT6687DR_FAN_CTRL_MASK;

	return vision_pump ? mask : mask & ~BIT(1);
}

static void vision_read_curve(struct nct6683_data *data, int channel,
			      struct vision_fan_curve *curve)
{
	int point;

	lockdep_assert_held(&data->update_lock);
	curve->mode = nct6683_read(data, nct6687dr_curve_mode_reg(channel));
	for (point = 0; point < NCT6687DR_CURVE_POINTS; point++) {
		u16 temp_reg = NCT6687DR_REG_CURVE_TEMP(channel, point);
		u16 output_reg = NCT6687DR_REG_CURVE_OUT_HI(channel, point);

		curve->temp[point] = nct6683_read(data, temp_reg);
		curve->output[point] = nct6683_read16(data, output_reg);
	}
}

static const char *vision_curve_error(struct nct6683_data *data, int channel,
				      const struct vision_fan_curve *curve, u16 engine)
{
	bool rpm = curve->mode == VISION_CURVE_MODE_RPM;
	int point;

	if (!rpm && curve->mode != NCT6687DR_CURVE_MODE_PWM)
		return "mode";
	if ((rpm || channel == 1) &&
	    (!(engine & NCT6687DR_FAN_ENGINE_LOCK) ||
	     !(engine & NCT6687DR_FAN_ENGINE_CHECK_DONE) ||
	     (engine & (NCT6687DR_FAN_ENGINE_PHASE | NCT6687DR_FAN_ENGINE_INVALID))))
		return "engine";
	if (channel == 1) {
		u16 speed = nct6683_read16(data, NCT6683_REG_FAN_RPM(channel));

		if (speed < 2500 || speed > 4000)
			return "pump-rpm";
		if (nct6683_read(data, NCT6683_REG_PWM(channel)) != 255)
			return "pump-duty";
	}
	for (point = 0; point < NCT6687DR_CURVE_POINTS; point++) {
		u16 output = curve->output[point];

		if (rpm && (output < VISION_RPM_MIN || output > VISION_RPM_MAX))
			return "rpm-range";
		if (!rpm && output > 255)
			return "wide";
		if (curve->temp[point] > NCT6687DR_CURVE_TEMP_MAX ||
		    (point && (curve->temp[point] < curve->temp[point - 1] ||
			       output < curve->output[point - 1])))
			return "invalid";
	}
	if (!curve->temp[NCT6687DR_CURVE_POINTS - 1])
		return "zero-temp";
	if (!curve->output[NCT6687DR_CURVE_POINTS - 1])
		return "zero-output";
	return NULL;
}

static void vision_setup_fans(struct nct6683_data *data)
{
	u16 candidates, engine;
	int channel;

	if (data->customer_id != 0x29e || !vision_probe(data))
		return;

	mutex_lock(&data->update_lock);
	candidates = vision_fan_candidates(data);
	engine = nct6683_read(data, NCT6687DR_REG_FAN_ENGINE_STS);
	for (channel = 0; channel < NCT6683_NUM_REG_FAN; channel++) {
		struct vision_fan_curve curve;

		if (!(candidates & BIT(channel)))
			continue;
		vision_read_curve(data, channel, &curve);
		vision_fan_rejection[channel] = vision_curve_error(data, channel, &curve, engine);
		if (vision_fan_rejection[channel])
			continue;
		data->have_fan_ctrl |= BIT(channel);
		if (channel != 1 && curve.mode == NCT6687DR_CURVE_MODE_PWM)
			data->have_curve |= BIT(channel);
		data->have_pwm |= BIT(channel);
	}
	vision_fan_mask = data->have_fan_ctrl;
	mutex_unlock(&data->update_lock);
}

static int vision_pump_set_mode(struct nct6683_data *data, bool manual)
{
	struct vision_fan_curve curve;
	u16 engine;
	int err = 0;

	if (!vision_pump || !vision_pump_channel(data, 1) ||
	    !(data->have_fan_ctrl & BIT(1)))
		return -EOPNOTSUPP;

	mutex_lock(&data->update_lock);
	if (manual) {
		vision_read_curve(data, 1, &curve);
		engine = nct6683_read(data, NCT6687DR_REG_FAN_ENGINE_STS);
		if (vision_curve_error(data, 1, &curve, engine) ||
		    nct6683_pwm_manual(data, 1)) {
			err = -EBUSY;
			goto out;
		}
		data->pwm_cmd[1] = 255;
		data->pwm_manual |= BIT(1);
		err = nct6683_fan_ctrl_update(data, 1, true, 255);
		if (!err && nct6683_pwm_manual(data, 1) &&
		    nct6683_read(data, NCT6683_REG_PWM(1)) == 255)
			goto out;
		if (!err)
			err = -EIO;
	}
	if (nct6683_pwm_manual(data, 1)) {
		int restore = nct6683_fan_ctrl_update(data, 1, false, -1);

		if (restore || nct6683_pwm_manual(data, 1)) {
			err = restore ?: -EIO;
			goto out;
		}
	}
	data->pwm_manual &= ~BIT(1);
out:
	mutex_unlock(&data->update_lock);
	return err;
}

static ssize_t msi_vision_fan_diag_show(struct device *dev,
					struct device_attribute *attr, char *buf)
{
	struct nct6683_data *data = dev_get_drvdata(dev);
	u16 candidates = vision_fan_candidates(data);
	u16 engine;
	int channel, point, len;

	if (data->customer_id != 0x29e)
		return -ENODATA;

	mutex_lock(&data->update_lock);
	engine = nct6683_read(data, NCT6687DR_REG_FAN_ENGINE_STS);
	len = sysfs_emit(buf, "candidates=0x%04x enabled=0x%04x engine=0x%02x\n",
			 candidates, data->have_fan_ctrl, engine);
	for (channel = 0; channel < NCT6683_NUM_REG_FAN; channel++) {
		struct vision_fan_curve curve;
		const char *reason;

		if (!(candidates & BIT(channel)))
			continue;
		vision_read_curve(data, channel, &curve);
		reason = vision_curve_error(data, channel, &curve, engine);
		len += sysfs_emit_at(buf, len, "fan%d probe=%s mode=0x%02x points=",
				     channel + 1, vision_fan_rejection[channel] ?: "ok", curve.mode);
		for (point = 0; point < NCT6687DR_CURVE_POINTS; point++)
			len += sysfs_emit_at(buf, len, "%s%u:%u", point ? "," : "",
					     curve.temp[point], curve.output[point]);
		len += sysfs_emit_at(buf, len, " now=%s\n", reason ?: "ok");
	}
	mutex_unlock(&data->update_lock);
	return len;
}
static DEVICE_ATTR_RO(msi_vision_fan_diag);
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
#if defined(MSI_VISION_FANS) && MSI_VISION_FANS
	&dev_attr_msi_vision_fan_diag.attr,
#endif
	NULL
};
static const struct attribute_group vision_group = {
	.attrs = vision_attrs,
};
