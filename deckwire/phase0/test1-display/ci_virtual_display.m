// ci_virtual_display.m - deckwire Phase 0, test 1 helper: makes ONE macOS virtual display and
// keeps it online until killed or until --seconds runs out.
//
// What it is for: exercising display_probe's virtual-display detection and measurement code
// on a machine without Punktfunk (the CI runner, or a Mac before Punktfunk is set up). It is
// NOT part of the Phase 0 verdict: test 1 measures Punktfunk's own virtual display while a
// stream runs. A rate measured on this display only says what macOS does with a bare virtual
// display that nothing draws to except the probe's window.
//
// PRIVATE API. CGVirtualDisplay, CGVirtualDisplayDescriptor, CGVirtualDisplaySettings and
// CGVirtualDisplayMode are undocumented CoreGraphics classes (the ones Punktfunk's macOS host
// uses). They are looked up by name at run time and every selector is checked before use, so
// the tool fails with a message, not a crash, on a macOS that changes them.
//
// Build:  clang -fobjc-arc -O2 -Wall -Wextra -framework Foundation -framework CoreGraphics \
//             ci_virtual_display.m -o ci_virtual_display
// Run:    ./ci_virtual_display [--width 1280] [--height 800] [--hz 90] [--seconds 0 (forever)]
//                              [--name TEXT] [--vendor 0x7fff] [--product 0x5046]
// The default vendor/product are Punktfunk's (0x7fff/0x5046), so display_probe lists the display
// as "Punktfunk virtual display": that is the detection path this helper exists to exercise.
// Prints "virtual display id N online: WxH@R" once macOS lists it, then waits. SIGINT/SIGTERM
// remove the display (so does any exit: macOS drops it with the process).

#import <CoreGraphics/CoreGraphics.h>
#import <Foundation/Foundation.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// Method shapes of the private classes, as declared for the compiler only. Nothing is linked
// against: the classes come from NSClassFromString and each selector is checked first.
@protocol DWVirtualDisplayDescriptor <NSObject>
- (void)setName:(NSString *)name;
- (void)setMaxPixelsWide:(unsigned int)v;
- (void)setMaxPixelsHigh:(unsigned int)v;
- (void)setSizeInMillimeters:(CGSize)size;
- (void)setVendorID:(unsigned int)v;
- (void)setProductID:(unsigned int)v;
- (void)setSerialNum:(unsigned int)v;
- (void)setQueue:(dispatch_queue_t)queue;
- (void)setRedPrimary:(CGPoint)p;
- (void)setGreenPrimary:(CGPoint)p;
- (void)setBluePrimary:(CGPoint)p;
- (void)setWhitePoint:(CGPoint)p;
@end

@protocol DWVirtualDisplay <NSObject>
- (id)initWithDescriptor:(id)descriptor;
- (BOOL)applySettings:(id)settings;
- (unsigned int)displayID;
@end

@protocol DWVirtualDisplaySettings <NSObject>
- (void)setHiDPI:(unsigned int)v;
- (void)setModes:(NSArray *)modes;
@end

@protocol DWVirtualDisplayMode <NSObject>
- (id)initWithWidth:(unsigned int)width height:(unsigned int)height refreshRate:(double)hz;
@end

static void die(const char *msg)
{
	fprintf(stderr, "error: %s\n", msg);
	exit(1);
}

static Class need_class(const char *name, const char *const *selectors)
{
	Class c = NSClassFromString([NSString stringWithUTF8String:name]);
	if (!c)
	{
		fprintf(stderr, "error: this macOS has no %s class: no private virtual display API\n", name);
		exit(1);
	}
	for (const char *const *s = selectors; *s; s++)
	{
		if (![c instancesRespondToSelector:NSSelectorFromString([NSString stringWithUTF8String:*s])])
		{
			fprintf(stderr, "error: %s does not respond to %s on this macOS\n", name, *s);
			exit(1);
		}
	}
	return c;
}

static unsigned long parse_num(const char *s, const char *what)
{
	char *end = NULL;
	unsigned long v = strtoul(s, &end, 0);
	if (!s[0] || *end)
	{
		fprintf(stderr, "error: %s needs a number, got '%s'\n", what, s);
		exit(2);
	}
	return v;
}

int main(int argc, char **argv)
{
	@autoreleasepool
	{
		unsigned width = 1280, height = 800, vendor = 0x7fff, product = 0x5046;
		double hz = 90, seconds = 0;
		const char *name = "deckwire CI virtual display";
		for (int i = 1; i < argc; i++)
		{
			const char *a = argv[i];
			if (!strcmp(a, "-h") || !strcmp(a, "--help"))
			{
				printf("usage: ci_virtual_display [--width 1280] [--height 800] [--hz 90] [--seconds 0]\n"
				       "                          [--name TEXT] [--vendor 0x7fff] [--product 0x5046]\n"
				       "Makes one virtual display (private CoreGraphics API) until killed or --seconds\n"
				       "(0 = until killed). For exercising display_probe; not a Phase 0 measurement.\n");
				return 0;
			}
			if (i + 1 >= argc)
			{
				fprintf(stderr, "error: %s needs a value (see --help)\n", a);
				return 2;
			}
			const char *v = argv[++i];
			if (!strcmp(a, "--width")) width = (unsigned)parse_num(v, a);
			else if (!strcmp(a, "--height")) height = (unsigned)parse_num(v, a);
			else if (!strcmp(a, "--hz")) hz = atof(v);
			else if (!strcmp(a, "--seconds")) seconds = atof(v);
			else if (!strcmp(a, "--name")) name = v;
			else if (!strcmp(a, "--vendor")) vendor = (unsigned)parse_num(v, a);
			else if (!strcmp(a, "--product")) product = (unsigned)parse_num(v, a);
			else
			{
				fprintf(stderr, "error: unknown option %s (see --help)\n", a);
				return 2;
			}
		}
		if (width < 64 || height < 64 || width > 8192 || height > 8192 || hz < 1 || hz > 500)
			die("size must be 64..8192 and --hz 1..500");

		static const char *const desc_sel[] = {
			"init", "setName:", "setMaxPixelsWide:", "setMaxPixelsHigh:", "setSizeInMillimeters:",
			"setVendorID:", "setProductID:", "setSerialNum:", "setQueue:", "setRedPrimary:",
			"setGreenPrimary:", "setBluePrimary:", "setWhitePoint:", NULL };
		static const char *const disp_sel[] = { "initWithDescriptor:", "applySettings:", "displayID", NULL };
		static const char *const set_sel[] = { "init", "setHiDPI:", "setModes:", NULL };
		static const char *const mode_sel[] = { "initWithWidth:height:refreshRate:", NULL };
		Class desc_class = need_class("CGVirtualDisplayDescriptor", desc_sel);
		Class disp_class = need_class("CGVirtualDisplay", disp_sel);
		Class set_class = need_class("CGVirtualDisplaySettings", set_sel);
		Class mode_class = need_class("CGVirtualDisplayMode", mode_sel);

		id<DWVirtualDisplayDescriptor> desc = (id<DWVirtualDisplayDescriptor>)[[desc_class alloc] init];
		if (!desc)
			die("CGVirtualDisplayDescriptor init returned nil");
		[desc setName:[NSString stringWithUTF8String:name]];
		[desc setMaxPixelsWide:width];
		[desc setMaxPixelsHigh:height];
		// Physical size at 96 dpi, so macOS treats it as an ordinary monitor (no HiDPI default).
		[desc setSizeInMillimeters:CGSizeMake(width * 25.4 / 96.0, height * 25.4 / 96.0)];
		[desc setVendorID:vendor];
		[desc setProductID:product];
		[desc setSerialNum:0x0d3c];
		[desc setQueue:dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0)];
		// BT.709 / sRGB primaries, D65 white.
		[desc setRedPrimary:CGPointMake(0.64, 0.33)];
		[desc setGreenPrimary:CGPointMake(0.30, 0.60)];
		[desc setBluePrimary:CGPointMake(0.15, 0.06)];
		[desc setWhitePoint:CGPointMake(0.3127, 0.3290)];

		id<DWVirtualDisplay> display = (id<DWVirtualDisplay>)[(id<DWVirtualDisplay>)[disp_class alloc]
		                                                      initWithDescriptor:desc];
		if (!display)
			die("the window server refused the virtual display (initWithDescriptor: returned nil)");
		const unsigned did = [display displayID];
		if (!did)
			die("the virtual display has no display id");

		// One mode only: Punktfunk notes that a list of several modes can abort the WindowServer.
		id mode = [(id<DWVirtualDisplayMode>)[mode_class alloc] initWithWidth:width height:height refreshRate:hz];
		id<DWVirtualDisplaySettings> settings = (id<DWVirtualDisplaySettings>)[[set_class alloc] init];
		if (!mode || !settings)
			die("could not make the display mode or settings");
		[settings setHiDPI:0];
		[settings setModes:@[ mode ]];
		if (![display applySettings:settings])
			die("applySettings: refused the mode");

		// Wait (up to 10 s) until macOS lists the display online with a mode.
		bool online = false;
		for (int i = 0; i < 100 && !online; i++)
		{
			uint32_t count = 0;
			CGDirectDisplayID ids[32];
			if (CGGetOnlineDisplayList(32, ids, &count) == kCGErrorSuccess)
				for (uint32_t k = 0; k < count; k++)
					online = online || ids[k] == did;
			if (!online)
				[NSThread sleepForTimeInterval:0.1];
		}
		if (!online)
		{
			fprintf(stderr, "error: display %u was created but never came online\n", did);
			return 1;
		}
		CGDisplayModeRef m = CGDisplayCopyDisplayMode(did);
		printf("virtual display id %u online: %zux%zu@%.2f (asked %ux%u@%.2f), vendor 0x%04x product 0x%04x\n",
		       did, m ? CGDisplayModeGetPixelWidth(m) : 0, m ? CGDisplayModeGetPixelHeight(m) : 0,
		       m ? CGDisplayModeGetRefreshRate(m) : 0.0, width, height, hz, CGDisplayVendorNumber(did),
		       CGDisplayModelNumber(did));
		CGDisplayModeRelease(m);
		fflush(stdout);

		// Wait for SIGINT/SIGTERM or the time limit; returning from main drops the display.
		signal(SIGINT, SIG_IGN);
		signal(SIGTERM, SIG_IGN);
		dispatch_source_t s_int = dispatch_source_create(DISPATCH_SOURCE_TYPE_SIGNAL, SIGINT, 0, dispatch_get_main_queue());
		dispatch_source_t s_term = dispatch_source_create(DISPATCH_SOURCE_TYPE_SIGNAL, SIGTERM, 0, dispatch_get_main_queue());
		__block bool stop = false;
		dispatch_source_set_event_handler(s_int, ^{ stop = true; });
		dispatch_source_set_event_handler(s_term, ^{ stop = true; });
		dispatch_resume(s_int);
		dispatch_resume(s_term);
		NSDate *deadline = seconds > 0 ? [NSDate dateWithTimeIntervalSinceNow:seconds] : [NSDate distantFuture];
		while (!stop && [deadline timeIntervalSinceNow] > 0)
			[[NSRunLoop mainRunLoop] runMode:NSDefaultRunLoopMode beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.2]];
		printf("removing virtual display %u\n", did);
		display = nil;
	}
	return 0;
}
