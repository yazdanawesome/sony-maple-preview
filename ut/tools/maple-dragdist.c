/* LD_PRELOAD for lomiri: Qt's start-drag distance in the shell is 10 px (qtmir reports
 * 96 dpi), but a finger on this 400 dpi panel moves 10-40 px during a tap, so taps turned
 * into flicks. Use 1.5 grid units instead (about 2 mm), like Android's touch slop. */
#include <stdlib.h>
int _ZNK11QStyleHints17startDragDistanceEv(const void *self)
{
	static int d;
	(void)self;
	if (!d) {
		const char *g = getenv("GRID_UNIT_PX");
		int gu = g ? atoi(g) : 0;
		d = gu > 0 ? gu * 3 / 2 : 30;
		if (d < 10) d = 10;
	}
	return d;
}
