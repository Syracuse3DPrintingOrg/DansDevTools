/* What the kernel's header says about the structures and numbers v4l2.py writes by hand, one a line. */
#include <linux/videodev2.h>
#include <stddef.h>
#include <stdio.h>
#define NUM(n) printf("VIDIOC_" #n " %lu\n", (unsigned long)VIDIOC_##n)
#define SIZE(s) printf("sizeof " #s " %zu\n", sizeof(struct s))
#define AT(s, f) printf(#s "." #f " %zu\n", offsetof(struct s, f))
#define VAL(v) printf(#v " %lu\n", (unsigned long)(__u32)(v))
int main(void)
{
	NUM(QUERYCAP); NUM(ENUM_FMT); NUM(S_FMT); NUM(REQBUFS); NUM(QUERYBUF); NUM(QBUF); NUM(DQBUF); NUM(STREAMON); NUM(STREAMOFF);
	NUM(S_PARM); NUM(G_CTRL); NUM(S_CTRL); NUM(QUERYCTRL); NUM(QUERYMENU); NUM(ENUM_FRAMESIZES); NUM(ENUM_FRAMEINTERVALS);
	SIZE(v4l2_capability); SIZE(v4l2_fmtdesc); SIZE(v4l2_format); SIZE(v4l2_requestbuffers); SIZE(v4l2_buffer); SIZE(v4l2_streamparm);
	SIZE(v4l2_control); SIZE(v4l2_queryctrl); SIZE(v4l2_querymenu); SIZE(v4l2_frmsizeenum); SIZE(v4l2_frmivalenum);
	AT(v4l2_capability, driver); AT(v4l2_capability, card); AT(v4l2_capability, bus_info); AT(v4l2_capability, capabilities); AT(v4l2_capability, device_caps);
	AT(v4l2_fmtdesc, type); AT(v4l2_fmtdesc, pixelformat);
	AT(v4l2_format, fmt.pix.width); AT(v4l2_format, fmt.pix.height); AT(v4l2_format, fmt.pix.pixelformat); AT(v4l2_format, fmt.pix.bytesperline); AT(v4l2_format, fmt.pix.sizeimage);
	AT(v4l2_streamparm, parm.capture.capability); AT(v4l2_streamparm, parm.capture.timeperframe.numerator); AT(v4l2_streamparm, parm.capture.timeperframe.denominator);
	AT(v4l2_requestbuffers, count); AT(v4l2_requestbuffers, type); AT(v4l2_requestbuffers, memory);
	AT(v4l2_buffer, index); AT(v4l2_buffer, type); AT(v4l2_buffer, bytesused); AT(v4l2_buffer, flags); AT(v4l2_buffer, memory); AT(v4l2_buffer, m.offset); AT(v4l2_buffer, length);
	AT(v4l2_queryctrl, id); AT(v4l2_queryctrl, type); AT(v4l2_queryctrl, name); AT(v4l2_queryctrl, minimum); AT(v4l2_queryctrl, maximum); AT(v4l2_queryctrl, step); AT(v4l2_queryctrl, default_value); AT(v4l2_queryctrl, flags);
	AT(v4l2_querymenu, id); AT(v4l2_querymenu, index); AT(v4l2_querymenu, name);
	AT(v4l2_control, id); AT(v4l2_control, value);
	AT(v4l2_frmsizeenum, pixel_format); AT(v4l2_frmsizeenum, type); AT(v4l2_frmsizeenum, discrete.width); AT(v4l2_frmsizeenum, discrete.height); AT(v4l2_frmsizeenum, stepwise.max_width); AT(v4l2_frmsizeenum, stepwise.min_height); AT(v4l2_frmsizeenum, stepwise.max_height);
	AT(v4l2_frmivalenum, width); AT(v4l2_frmivalenum, height); AT(v4l2_frmivalenum, type); AT(v4l2_frmivalenum, discrete.numerator); AT(v4l2_frmivalenum, discrete.denominator);
	VAL(V4L2_CAP_VIDEO_CAPTURE); VAL(V4L2_CAP_VIDEO_M2M); VAL(V4L2_CAP_VIDEO_M2M_MPLANE); VAL(V4L2_CAP_META_CAPTURE); VAL(V4L2_CAP_STREAMING); VAL(V4L2_CAP_DEVICE_CAPS); VAL(V4L2_CAP_TIMEPERFRAME);
	VAL(V4L2_BUF_TYPE_VIDEO_CAPTURE); VAL(V4L2_MEMORY_MMAP); VAL(V4L2_BUF_FLAG_ERROR);
	VAL(V4L2_CTRL_FLAG_NEXT_CTRL); VAL(V4L2_CTRL_FLAG_DISABLED); VAL(V4L2_CTRL_FLAG_GRABBED); VAL(V4L2_CTRL_FLAG_READ_ONLY); VAL(V4L2_CTRL_FLAG_INACTIVE); VAL(V4L2_CTRL_FLAG_WRITE_ONLY);
	VAL(V4L2_CTRL_TYPE_INTEGER); VAL(V4L2_CTRL_TYPE_BOOLEAN); VAL(V4L2_CTRL_TYPE_MENU); VAL(V4L2_CTRL_TYPE_BUTTON); VAL(V4L2_CTRL_TYPE_INTEGER_MENU);
	VAL(V4L2_FRMSIZE_TYPE_DISCRETE); VAL(V4L2_FRMIVAL_TYPE_DISCRETE); VAL(V4L2_PIX_FMT_MJPEG); VAL(V4L2_PIX_FMT_YUYV);
	VAL(V4L2_CID_EXPOSURE_AUTO); VAL(V4L2_CID_EXPOSURE_ABSOLUTE); VAL(V4L2_CID_FOCUS_ABSOLUTE); VAL(V4L2_CID_FOCUS_AUTO); VAL(V4L2_CID_ZOOM_ABSOLUTE); VAL(V4L2_CID_AUTO_WHITE_BALANCE);
	VAL(V4L2_CID_WHITE_BALANCE_TEMPERATURE); VAL(V4L2_CID_AUTOGAIN); VAL(V4L2_CID_GAIN); VAL(V4L2_CID_BRIGHTNESS); VAL(V4L2_CID_AUTOBRIGHTNESS); VAL(V4L2_CID_HUE); VAL(V4L2_CID_HUE_AUTO);
	VAL(V4L2_CID_FLASH_TORCH_INTENSITY); VAL(V4L2_CID_FLASH_LED_MODE); VAL(V4L2_CID_ILLUMINATORS_1); VAL(V4L2_CID_ILLUMINATORS_2); VAL(V4L2_CID_PAN_ABSOLUTE); VAL(V4L2_CID_TILT_ABSOLUTE);
	VAL(V4L2_CID_CONTRAST); VAL(V4L2_CID_SATURATION); VAL(V4L2_CID_SHARPNESS); VAL(V4L2_CID_GAMMA); VAL(V4L2_CID_BACKLIGHT_COMPENSATION); VAL(V4L2_CID_POWER_LINE_FREQUENCY); VAL(V4L2_CID_EXPOSURE_AUTO_PRIORITY);
	return 0;
}
