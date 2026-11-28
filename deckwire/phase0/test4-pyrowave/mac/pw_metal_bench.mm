// pw_metal_bench.mm - deckwire Phase 0, test 4: PyroWave Metal encoder round trip and timing.
//
// Built and run on a hosted macOS 26 VM by CI (deckwire-mac-tools workflow); not yet run on real hardware.
//
// What it does, per bitrate (default 100,150,200,300,400 Mbit/s at 90 fps):
//   1. Write pass: encodes every source frame once from an NV12 full-range IOSurface with
//      pyrowave_encoder_encode_gpu(), packetizes each frame as ONE packet and writes a PWV1
//      file (upstream bitstream/bitstream.md) that upstream pyrowave-decode can read.
//      Each frame is also decoded back on the Mac with the Metal decoder and compared with
//      the source (PSNR). That is a self-check only: the real test is the Deck decode.
//   2. Timing runs: encodes N frames (cycling through the source) after a warm-up, both
//      "paced" (one frame per 1/fps, like a real stream) and "burst" (back to back), and
//      reports per-frame latency: min / median / p95 / p99 / max, plus the GPU time of each
//      encode from upstream's bench hook. Per-pass GPU timestamps stay OFF during these runs;
//      they are collected in one separate run at the very end (--no-pass-report skips it).
//   Every frame's size is read from the encoder's block metadata BEFORE packetize(), so a
//   budget overshoot is counted, and one that ran past the GPU buffer stops the run instead
//   of packetizing out-of-bounds memory.
//
// Build: ./build.sh  (clang++ from the Xcode Command Line Tools). It copies upstream metal/
// (deckwire/.upstream/pyrowave, commit a32b05e, MIT, Copyright (c) 2026 Hans-Kristian
// Arntzen) into build/, applies the same RDO-saving clamp guard the Mac host ships (mac-host
// series patch 2; it never changes a value at the pinned commit) unless UNPATCHED=1, and records
// which variant was built. Run ./pw_metal_bench --help.
//
// API usage notes, checked against metal/pyrowave_metal.h and metal/pyrowave_encoder.mm:
//   - Metal objects cross the C ABI as void *; under ARC we pass (__bridge void *).
//   - pyrowave_encoder_encode_gpu() submits and returns without blocking. The packet
//     queries (compute_num_packets / packetize) block until the GPU has finished, and are
//     only valid for the most recent encode. Encoding again clobbers the previous result.
//   - packet_boundary is a soft cap: one coded 32x32 block is never split, so a packet can
//     exceed it. The first packet starts with the 8-byte start-of-frame header.
//   - rate_control.maximum_bitstream_size is the whole frame budget in bytes, sequence
//     header included; the encoder rounds it down to a multiple of 4.
//   - The library creates Metal objects without its own autorelease pool, so every frame
//     here runs inside @autoreleasepool.
//   - Encoders and decoders are destroyed before the device.
//   - All PyroWave calls are made from the main thread.

#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <CoreVideo/CoreVideo.h>
#import <IOSurface/IOSurfaceRef.h>

#include "pyrowave_metal.h"
#include "pyrowave_bitstream.hpp" // PyroWave::BitstreamSequenceHeader, for the PWV1 file header

#include <algorithm>
#include <cctype>
#include <cerrno>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <mutex>
#include <string>
#include <sys/stat.h>
#include <sys/utsname.h>
#include <thread>
#include <vector>

using Clock = std::chrono::steady_clock;

// ---------------------------------------------------------------------------
// Messages from the library. Kept so the GPU timing report can be parsed.

static std::mutex g_msg_lock;
static std::vector<std::string> g_messages;
static bool g_quiet_messages = false;

static void on_message(void *, const char *msg)
{
	std::lock_guard<std::mutex> hold(g_msg_lock);
	g_messages.emplace_back(msg ? msg : "");
	if (!g_quiet_messages)
		fprintf(stderr, "pyrowave: %s\n", msg ? msg : "");
}

static std::vector<std::string> take_messages()
{
	std::lock_guard<std::mutex> hold(g_msg_lock);
	std::vector<std::string> out;
	out.swap(g_messages);
	return out;
}

// ---------------------------------------------------------------------------
// y4m (8-bit 4:2:0 only)

struct Y4MClip
{
	int width = 0, height = 0;
	bool full_range = false;
	bool center_chroma = false;
	std::string params;
	std::vector<std::vector<uint8_t>> y, cb, cr;
};

static bool read_line(FILE *f, std::string &line)
{
	line.clear();
	int c;
	while ((c = fgetc(f)) != EOF && c != '\n')
		line += char(c);
	return c != EOF || !line.empty();
}

static bool load_y4m(const char *path, int max_frames, Y4MClip &clip)
{
	FILE *f = fopen(path, "rb");
	if (!f)
	{
		fprintf(stderr, "error: cannot open %s: %s\n", path, strerror(errno));
		return false;
	}
	std::string header;
	if (!read_line(f, header) || header.compare(0, 10, "YUV4MPEG2 ") != 0)
	{
		fprintf(stderr, "error: %s is not a YUV4MPEG2 file\n", path);
		fclose(f);
		return false;
	}
	clip.params = header.substr(10);
	std::string chroma = "420";
	size_t pos = 0;
	while (pos < clip.params.size())
	{
		size_t end = clip.params.find(' ', pos);
		if (end == std::string::npos)
			end = clip.params.size();
		std::string tok = clip.params.substr(pos, end - pos);
		if (!tok.empty())
		{
			if (tok[0] == 'W') clip.width = atoi(tok.c_str() + 1);
			else if (tok[0] == 'H') clip.height = atoi(tok.c_str() + 1);
			else if (tok[0] == 'C') chroma = tok.substr(1);
			else if (tok == "XCOLORRANGE=FULL") clip.full_range = true;
		}
		pos = end + 1;
	}
	clip.center_chroma = clip.params.find("jpeg") != std::string::npos ||
	                     clip.params.find("JPEG") != std::string::npos;
	// 420, 420jpeg, 420mpeg2 and 420paldv are 8-bit; 420p10/p12/p16 are not supported.
	const bool high_depth = chroma.size() > 4 && chroma.compare(0, 4, "420p") == 0 && isdigit((unsigned char)chroma[4]);
	if (chroma.compare(0, 3, "420") != 0 || high_depth)
	{
		fprintf(stderr, "error: only 8-bit 4:2:0 y4m is supported, got C%s\n", chroma.c_str());
		fclose(f);
		return false;
	}
	if (clip.width <= 0 || clip.height <= 0 || (clip.width & 1) || (clip.height & 1))
	{
		fprintf(stderr, "error: bad or odd frame size %dx%d\n", clip.width, clip.height);
		fclose(f);
		return false;
	}
	const size_t ys = size_t(clip.width) * clip.height;
	const size_t cs = ys / 4;
	std::string line;
	while ((max_frames <= 0 || int(clip.y.size()) < max_frames) && read_line(f, line))
	{
		if (line.compare(0, 5, "FRAME") != 0)
		{
			fprintf(stderr, "error: bad frame marker in %s\n", path);
			fclose(f);
			return false;
		}
		std::vector<uint8_t> y(ys), cb(cs), cr(cs);
		if (fread(y.data(), 1, ys, f) != ys || fread(cb.data(), 1, cs, f) != cs ||
		    fread(cr.data(), 1, cs, f) != cs)
		{
			fprintf(stderr, "warning: truncated frame %zu ignored\n", clip.y.size());
			break;
		}
		clip.y.push_back(std::move(y));
		clip.cb.push_back(std::move(cb));
		clip.cr.push_back(std::move(cr));
	}
	fclose(f);
	if (clip.y.empty())
	{
		fprintf(stderr, "error: no frames in %s\n", path);
		return false;
	}
	return true;
}

// ---------------------------------------------------------------------------
// NV12 full-range IOSurfaces ('420f', the format ScreenCaptureKit delivers)

static CVPixelBufferRef make_nv12_surface(const Y4MClip &clip, size_t index)
{
	NSDictionary *attrs = @{
		(__bridge NSString *)kCVPixelBufferIOSurfacePropertiesKey : @{},
		(__bridge NSString *)kCVPixelBufferMetalCompatibilityKey : @YES,
	};
	CVPixelBufferRef pb = nullptr;
	CVReturn rv = CVPixelBufferCreate(kCFAllocatorDefault, clip.width, clip.height,
	                                  kCVPixelFormatType_420YpCbCr8BiPlanarFullRange,
	                                  (__bridge CFDictionaryRef)attrs, &pb);
	if (rv != kCVReturnSuccess || !pb)
	{
		fprintf(stderr, "error: CVPixelBufferCreate failed (%d)\n", int(rv));
		return nullptr;
	}
	if (CVPixelBufferLockBaseAddress(pb, 0) != kCVReturnSuccess)
	{
		fprintf(stderr, "error: CVPixelBufferLockBaseAddress failed\n");
		CVPixelBufferRelease(pb);
		return nullptr;
	}
	auto *ydst = static_cast<uint8_t *>(CVPixelBufferGetBaseAddressOfPlane(pb, 0));
	auto *cdst = static_cast<uint8_t *>(CVPixelBufferGetBaseAddressOfPlane(pb, 1));
	const size_t ystride = CVPixelBufferGetBytesPerRowOfPlane(pb, 0);
	const size_t cstride = CVPixelBufferGetBytesPerRowOfPlane(pb, 1);
	const int w = clip.width, h = clip.height, cw = w / 2, ch = h / 2;
	for (int row = 0; row < h; row++)
		memcpy(ydst + row * ystride, clip.y[index].data() + size_t(row) * w, size_t(w));
	for (int row = 0; row < ch; row++)
	{
		uint8_t *d = cdst + row * cstride;
		const uint8_t *u = clip.cb[index].data() + size_t(row) * cw;
		const uint8_t *v = clip.cr[index].data() + size_t(row) * cw;
		for (int x = 0; x < cw; x++)
		{
			d[2 * x] = u[x];     // Cb first: NV12 / '420f' is CbCr interleaved
			d[2 * x + 1] = v[x];
		}
	}
	CVPixelBufferUnlockBaseAddress(pb, 0);
	return pb;
}

// ---------------------------------------------------------------------------
// PWV1 file (bitstream.md, "Raw disk format specification")

struct PWV1Header
{
	uint32_t magic;
	PyroWave::BitstreamSequenceHeader pyro;
	uint32_t frame_rate_num;
	uint32_t frame_rate_den;
	uint8_t reference_bit_depth;
	uint8_t header_version;
	uint8_t padding[2];
};
static_assert(sizeof(PWV1Header) == 24, "PWV1Header must be 24 bytes");

static bool write_pwv1_header(FILE *f, const Y4MClip &clip, int fps)
{
	PWV1Header h;
	memset(&h, 0, sizeof(h));
	h.magic = uint32_t('P') | (uint32_t('W') << 8) | (uint32_t('V') << 16) | (uint32_t('1') << 24);
	h.pyro.width_minus_1 = uint32_t(clip.width - 1);
	h.pyro.height_minus_1 = uint32_t(clip.height - 1);
	h.pyro.chroma_resolution = PyroWave::CHROMA_RESOLUTION_420;
	h.pyro.chroma_siting = clip.center_chroma ? 0 /* CENTER */ : 1 /* LEFT */;
	h.pyro.color_primaries = 0;   // sRGB / BT.709
	h.pyro.transfer_function = 0; // sRGB
	h.pyro.ycbcr_transform = 0;   // BT.709
	h.pyro.ycbcr_range = clip.full_range ? 0 /* FULL */ : 1 /* LIMITED */;
	h.frame_rate_num = uint32_t(fps);
	h.frame_rate_den = 1;
	h.reference_bit_depth = 8;
	h.header_version = 1;
	return fwrite(&h, sizeof(h), 1, f) == 1;
}

// ---------------------------------------------------------------------------
// Statistics

struct Stats
{
	double min = 0, median = 0, p95 = 0, p99 = 0, max = 0, mean = 0;
	size_t n = 0;
};

static Stats stats_of(std::vector<double> v)
{
	Stats s;
	if (v.empty())
		return s;
	std::sort(v.begin(), v.end());
	auto pct = [&](double p) {
		size_t i = size_t(std::ceil(p * double(v.size()))) ;
		i = i == 0 ? 0 : i - 1;
		return v[std::min(i, v.size() - 1)];
	};
	s.n = v.size();
	s.min = v.front();
	s.max = v.back();
	s.median = pct(0.5);
	s.p95 = pct(0.95);
	s.p99 = pct(0.99);
	double sum = 0;
	for (double x : v)
		sum += x;
	s.mean = sum / double(v.size());
	return s;
}

static std::string stats_json(const Stats &s)
{
	char buf[256];
	snprintf(buf, sizeof(buf),
	         "{\"n\": %zu, \"min\": %.4f, \"median\": %.4f, \"p95\": %.4f, \"p99\": %.4f, \"max\": %.4f, \"mean\": %.4f}",
	         s.n, s.min, s.median, s.p95, s.p99, s.max, s.mean);
	return buf;
}

static double psnr(const uint8_t *a, const uint8_t *b, size_t n)
{
	double sse = 0;
	for (size_t i = 0; i < n; i++)
	{
		double d = double(a[i]) - double(b[i]);
		sse += d * d;
	}
	if (sse <= 0)
		return 99.0;
	return 10.0 * std::log10(255.0 * 255.0 / (sse / double(n)));
}

// Minimal JSON string escaping for paths and labels.
static std::string jesc(const std::string &s)
{
	std::string o;
	for (char c : s)
	{
		if (c == '"' || c == '\\') { o += '\\'; o += c; }
		else if (static_cast<unsigned char>(c) < 0x20) o += ' ';
		else o += c;
	}
	return o;
}

static double ms_since(Clock::time_point a, Clock::time_point b)
{
	return std::chrono::duration<double, std::milli>(b - a).count();
}

// GPU busy before the run, from the IOAccelerator's "Device Utilization %" statistic
// (ioreg, no sudo). Returns -1 when it cannot be read. Unverified on macOS 26.
static int gpu_utilization_pct()
{
	FILE *p = popen("/usr/sbin/ioreg -r -d 1 -w 0 -c IOAccelerator 2>/dev/null", "r");
	if (!p)
		return -1;
	char line[4096];
	int best = -1;
	const char *key = "\"Device Utilization %\"=";
	while (fgets(line, sizeof(line), p))
	{
		const char *hit = strstr(line, key);
		while (hit)
		{
			best = std::max(best, atoi(hit + strlen(key)));
			hit = strstr(hit + 1, key);
		}
	}
	pclose(p);
	return best;
}

// ---------------------------------------------------------------------------
// Options

struct Options
{
	const char *input = nullptr;
	std::string out_dir = "pw-metal-out";
	std::vector<double> mbps = { 100, 150, 200, 300, 400 };
	int fps = 90;
	int warmup = 60;
	int frames = 900;
	int max_source_frames = 180;
	bool paced = true;
	bool burst = true;
	size_t mtu = 1400;
	bool verify = true;
	bool pass_report = true;
	std::string label = "unlabelled";
};

static void usage()
{
	printf(
		"pw_metal_bench - PyroWave Metal encoder round trip and timing (deckwire Phase 0, test 4)\n"
		"\n"
		"usage: pw_metal_bench INPUT.y4m [options]\n"
		"  --out DIR            output directory (default pw-metal-out)\n"
		"  --mbps LIST          comma separated bitrates in Mbit/s (default 100,150,200,300,400)\n"
		"  --fps N              frame rate used for the byte budget and pacing (default 90)\n"
		"  --frames N           timed frames per bitrate and mode (default 900 = 10 s at 90 fps)\n"
		"  --warmup N           untimed frames before each timed run (default 60)\n"
		"  --max-source-frames N  frames loaded from INPUT (default 180)\n"
		"  --mode paced|burst|both  timing mode (default both)\n"
		"  --mtu N              packet boundary for the timed packetize, bytes (default 1400; 0 = skip)\n"
		"  --no-verify          skip the Metal self-decode and PSNR in the write pass\n"
		"  --no-pass-report     skip the separate per-pass GPU timestamp run at the end\n"
		"  --label TEXT         free text stored with the results, e.g. idle or wow-running\n"
		"\n"
		"Budget per frame = Mbit/s * 1e6 / 8 / fps, rounded down to a multiple of 4.\n"
		"Writes DIR/metal_<mbps>mbps.pwv1, DIR/manifest.json, DIR/timing.csv, DIR/summary.json.\n"
		"Environment: PYROWAVE_PRECISION=0|1|2 (default 1) is read by the library.\n");
}

static bool parse_args(int argc, char **argv, Options &o)
{
	for (int i = 1; i < argc; i++)
	{
		std::string a = argv[i];
		auto next = [&](const char *name) -> const char * {
			if (i + 1 >= argc)
			{
				fprintf(stderr, "error: %s needs a value\n", name);
				exit(2);
			}
			return argv[++i];
		};
		if (a == "-h" || a == "--help") { usage(); exit(0); }
		else if (a == "--out") o.out_dir = next("--out");
		else if (a == "--fps") o.fps = atoi(next("--fps"));
		else if (a == "--frames") o.frames = atoi(next("--frames"));
		else if (a == "--warmup") o.warmup = atoi(next("--warmup"));
		else if (a == "--max-source-frames") o.max_source_frames = atoi(next("--max-source-frames"));
		else if (a == "--mtu") o.mtu = size_t(atol(next("--mtu")));
		else if (a == "--no-verify") o.verify = false;
		else if (a == "--no-pass-report") o.pass_report = false;
		else if (a == "--label") o.label = next("--label");
		else if (a == "--mode")
		{
			std::string m = next("--mode");
			o.paced = (m == "paced" || m == "both");
			o.burst = (m == "burst" || m == "both");
			if (!o.paced && !o.burst) { fprintf(stderr, "error: --mode must be paced, burst or both\n"); return false; }
		}
		else if (a == "--mbps")
		{
			o.mbps.clear();
			std::string list = next("--mbps");
			size_t pos = 0;
			while (pos <= list.size())
			{
				size_t end = list.find(',', pos);
				if (end == std::string::npos) end = list.size();
				double v = atof(list.substr(pos, end - pos).c_str());
				if (v <= 0) { fprintf(stderr, "error: bad bitrate in --mbps\n"); return false; }
				o.mbps.push_back(v);
				pos = end + 1;
			}
		}
		else if (!a.empty() && a[0] == '-') { fprintf(stderr, "error: unknown option %s (see --help)\n", a.c_str()); return false; }
		else if (!o.input) o.input = argv[i];
		else { fprintf(stderr, "error: more than one input file\n"); return false; }
	}
	if (!o.input) { usage(); return false; }
	if (o.fps <= 0 || o.frames <= 0 || o.warmup < 0) { fprintf(stderr, "error: bad --fps/--frames/--warmup\n"); return false; }
	return true;
}

static void check(pyrowave_result r, const char *what)
{
	if (r != PYROWAVE_SUCCESS)
	{
		fprintf(stderr, "error: %s failed: %s (%d)\n", what, pyrowave_result_to_string(r), int(r));
		exit(1);
	}
}

// ---------------------------------------------------------------------------

#ifndef PW_BENCH_ENCODER_VARIANT
#define PW_BENCH_ENCODER_VARIANT "unknown (not built with build.sh)"
#endif

// The bench hook in upstream metal/pyrowave_encoder.mm (compiled in with
// -DPYROWAVE_METAL_BENCH_HOOKS): GPUEndTime - GPUStartTime of the last encode command
// buffer in ms, set by the first packet query that waits for it. Needs no counters.
#ifdef PYROWAVE_METAL_BENCH_HOOKS
extern "C" double pyrowave_bench_last_gpu_ms(pyrowave_encoder encoder);
static double last_gpu_ms(pyrowave_encoder e) { return pyrowave_bench_last_gpu_ms(e); }
static const bool kBenchHooks = true;
#else
static double last_gpu_ms(pyrowave_encoder) { return -1.0; }
static const bool kBenchHooks = false;
#endif

// Frame size and memory safety from the encoder's own block metadata, read BEFORE
// packetize(). The GPU packer has no bounds check and packetize() memcpys every block,
// so a frame whose blocks end past the mapped bitstream buffer must never be packetized.
struct FrameCheck
{
	size_t frame_bytes = 0; // 8-byte start-of-frame header + every coded block = what packetize writes
	size_t max_end = 0;     // furthest byte any block reaches in the GPU bitstream buffer
	size_t mapped_size = 0; // that buffer's size
	bool safe = true;
};

static FrameCheck check_frame(pyrowave_encoder enc)
{
	const void *bs = nullptr, *meta = nullptr;
	size_t bs_size = 0, meta_size = 0;
	check(pyrowave_encoder_get_mapped_raw_bitstream(enc, &bs, &bs_size, &meta, &meta_size),
	      "pyrowave_encoder_get_mapped_raw_bitstream");
	// metal/pyrowave_bitstream.hpp: BitstreamPacket { uint32_t offset_u32, num_words; }, one per 32x32 block.
	const auto *m = static_cast<const uint32_t *>(meta);
	const size_t n = meta_size / (2 * sizeof(uint32_t));
	size_t words = 0;
	FrameCheck fc;
	for (size_t i = 0; i < n; i++)
	{
		const size_t off = m[2 * i], nw = m[2 * i + 1];
		if (!nw)
			continue;
		words += nw;
		fc.max_end = std::max(fc.max_end, (off + nw) * sizeof(uint32_t));
	}
	fc.frame_bytes = 8 + words * sizeof(uint32_t);
	fc.mapped_size = bs_size;
	fc.safe = fc.max_end <= bs_size;
	return fc;
}

static void stop_unsafe(const FrameCheck &fc, double mbps, size_t budget)
{
	fprintf(stderr,
	        "error: at %g Mbit/s (budget %zu B) a frame's blocks reach byte %zu of a %zu-byte GPU bitstream buffer.\n"
	        "The encoder overshot its budget past the buffer's slack: the GPU already wrote out of bounds,\n"
	        "and packetize() would read past the buffer. Stopping. Record this as a FAIL (encoder overshoot).\n",
	        mbps, budget, fc.max_end, fc.mapped_size);
	exit(3);
}

struct RunResult
{
	double mbps;
	size_t budget;
	std::string mode;
	Stats submit_ms, ready_ms, packetize_ms, total_ms, gpu_ms, bytes, packets;
	size_t oversized_packets = 0;
	size_t overshoot_frames = 0;
	double wall_s = 0;
};

int main(int argc, char **argv)
{
	@autoreleasepool
	{
		Options opt;
		if (!parse_args(argc, argv, opt))
			return 2;

		// Production behaviour for the timed runs: no per-pass timestamps, concurrent dispatch.
		for (const char *var : { "PYROWAVE_TIMESTAMPS", "PYROWAVE_BENCH_SERIAL" })
		{
			if (getenv(var))
			{
				printf("note: unsetting %s for this run\n", var);
				unsetenv(var);
			}
		}

		Y4MClip clip;
		if (!load_y4m(opt.input, opt.max_source_frames, clip))
			return 1;
		printf("source: %s, %dx%d, %zu frames, %s range%s\n", opt.input, clip.width, clip.height,
		       clip.y.size(), clip.full_range ? "full" : "LIMITED",
		       clip.full_range ? "" : " (warning: the Mac capture path is full range)");
		printf("encoder variant: %s; GPU time per frame: %s\n", PW_BENCH_ENCODER_VARIANT,
		       kBenchHooks ? "from the bench hook" : "not available (build without PYROWAVE_METAL_BENCH_HOOKS)");

		mkdir(opt.out_dir.c_str(), 0755);

		uint32_t vmaj = 0, vmin = 0, vpat = 0;
		pyrowave_get_api_version(&vmaj, &vmin, &vpat);

		id<MTLDevice> mtl = MTLCreateSystemDefaultDevice();
		if (!mtl)
		{
			NSArray<id<MTLDevice>> *all = MTLCopyAllDevices();
			mtl = all.count ? all[0] : nil;
		}
		if (!mtl)
		{
			fprintf(stderr, "error: no Metal device\n");
			return 1;
		}
		printf("Metal device: %s; PyroWave Metal API %u.%u.%u; PYROWAVE_PRECISION=%s\n",
		       mtl.name.UTF8String, vmaj, vmin, vpat,
		       getenv("PYROWAVE_PRECISION") ? getenv("PYROWAVE_PRECISION") : "(default 1)");
		if (!pyrowave_device_is_supported((__bridge void *)mtl))
		{
			fprintf(stderr, "error: pyrowave_device_is_supported() says no (needs Apple7 GPU family or newer)\n");
			return 1;
		}

		pyrowave_device_create_info dci = {};
		dci.mtl_device = (__bridge void *)mtl;
		dci.message_callback = on_message;
		dci.message_userdata = nullptr;
		pyrowave_device dev = nullptr;
		auto t_dev = Clock::now();
		check(pyrowave_device_create(&dci, &dev), "pyrowave_device_create");

		pyrowave_encoder_create_info eci = {};
		eci.device = dev;
		eci.width = clip.width;
		eci.height = clip.height;
		eci.chroma = PYROWAVE_CHROMA_SUBSAMPLING_420;
		pyrowave_encoder enc = nullptr;
		check(pyrowave_encoder_create(&eci, &enc), "pyrowave_encoder_create");

		pyrowave_decoder_create_info decci = {};
		decci.device = dev;
		decci.width = clip.width;
		decci.height = clip.height;
		decci.chroma = PYROWAVE_CHROMA_SUBSAMPLING_420;
		pyrowave_decoder dec = nullptr;
		if (opt.verify)
			check(pyrowave_decoder_create(&decci, &dec), "pyrowave_decoder_create");
		printf("device + encoder%s created in %.0f ms (includes shader compilation)\n",
		       opt.verify ? " + decoder" : "", ms_since(t_dev, Clock::now()));

		// Source frames into IOSurfaces once, so uploads are never timed.
		std::vector<CVPixelBufferRef> pixbufs;
		for (size_t i = 0; i < clip.y.size(); i++)
		{
			CVPixelBufferRef pb = make_nv12_surface(clip, i);
			if (!pb)
				return 1;
			IOSurfaceRef s = CVPixelBufferGetIOSurface(pb);
			if (!s || IOSurfaceGetPlaneCount(s) != 2)
			{
				fprintf(stderr, "error: pixel buffer is not a biplanar IOSurface\n");
				return 1;
			}
			pixbufs.push_back(pb);
		}

		// Decode targets for the self-check: three r8Unorm textures, shader-writable,
		// shared storage so the CPU can read them back.
		id<MTLCommandQueue> queue = [mtl newCommandQueue];
		id<MTLTexture> planes[3] = { nil, nil, nil };
		for (int i = 0; i < 3; i++)
		{
			MTLTextureDescriptor *d = [MTLTextureDescriptor
					texture2DDescriptorWithPixelFormat:MTLPixelFormatR8Unorm
					                             width:NSUInteger(i ? clip.width / 2 : clip.width)
					                            height:NSUInteger(i ? clip.height / 2 : clip.height)
					                         mipmapped:NO];
			d.usage = MTLTextureUsageShaderWrite | MTLTextureUsageShaderRead;
			d.storageMode = MTLStorageModeShared;
			planes[i] = [mtl newTextureWithDescriptor:d];
			if (!planes[i])
			{
				fprintf(stderr, "error: cannot allocate decode texture\n");
				return 1;
			}
		}

		int gpu_busy_before = -1;
		for (int i = 0; i < 3; i++)
		{
			gpu_busy_before = std::max(gpu_busy_before, gpu_utilization_pct());
			std::this_thread::sleep_for(std::chrono::milliseconds(500));
		}
		if (gpu_busy_before >= 0)
			printf("GPU busy before the run (ioreg Device Utilization, max of 3 samples): %d%%\n", gpu_busy_before);
		else
			printf("GPU busy before the run: could not read it from ioreg; note it by hand\n");

		const size_t huge_boundary = std::numeric_limits<size_t>::max() / 4;
		std::vector<pyrowave_packet> packets(64);
		std::string manifest_entries;
		std::vector<RunResult> results;
		std::string csv = "label,variant,mode,mbps,budget_bytes,frame,submit_ms,ready_ms,packetize_ms,total_ms,gpu_ms,bytes,packets\n";
		const auto period = std::chrono::duration_cast<Clock::duration>(
				std::chrono::duration<double>(1.0 / double(opt.fps)));

		for (double mbps : opt.mbps)
		{
			const size_t budget = size_t(mbps * 1e6 / 8.0 / double(opt.fps)) & ~size_t(3);
			const size_t scratch_size = budget * 2 + (1u << 20);
			std::vector<uint8_t> scratch(scratch_size);
			pyrowave_rate_control rc = {};
			rc.maximum_bitstream_size = budget;
			printf("\n== %g Mbit/s at %d fps: budget %zu bytes per frame ==\n", mbps, opt.fps, budget);

			// ---- Write pass (+ Metal self-decode) ----
			char fname[64];
			snprintf(fname, sizeof(fname), "metal_%gmbps.pwv1", mbps);
			std::string path = opt.out_dir + "/" + fname;
			FILE *f = fopen(path.c_str(), "wb");
			if (!f || !write_pwv1_header(f, clip, opt.fps))
			{
				fprintf(stderr, "error: cannot write %s\n", path.c_str());
				return 1;
			}
			double psnr_sum[3] = { 0, 0, 0 };
			double psnr_min_y = 1e9;
			size_t write_overshoots = 0, max_bytes = 0;
			for (size_t i = 0; i < pixbufs.size(); i++)
			{
				@autoreleasepool
				{
					pyrowave_gpu_input input = {};
					input.planes[0] = (void *)CVPixelBufferGetIOSurface(pixbufs[i]);
					check(pyrowave_encoder_encode_gpu(enc, &input, &rc), "pyrowave_encoder_encode_gpu");
					size_t n = 0;
					check(pyrowave_encoder_compute_num_packets(enc, huge_boundary, &n), "compute_num_packets");
					const FrameCheck fc = check_frame(enc);
					if (!fc.safe)
						stop_unsafe(fc, mbps, budget);
					if (fc.frame_bytes > budget)
						write_overshoots++;
					if (fc.frame_bytes > scratch.size())
						scratch.resize(fc.frame_bytes + 4096);
					if (packets.size() < n)
						packets.resize(n);
					size_t out_n = 0;
					check(pyrowave_encoder_packetize(enc, packets.data(), huge_boundary, &out_n,
					                                 scratch.data(), scratch.size()), "packetize");
					if (out_n == 0)
					{
						fprintf(stderr, "error: frame %zu: packetize returned no packets (output buffer of %zu bytes "
						        "too small for the %zu-byte frame?)\n", i, scratch.size(), fc.frame_bytes);
						return 1;
					}
					if (out_n != 1 || packets[0].offset != 0 || packets[0].size != fc.frame_bytes)
					{
						fprintf(stderr, "error: frame %zu: expected one packet of %zu bytes at offset 0, got %zu "
						        "packets (first: offset %zu, %zu bytes)\n", i, fc.frame_bytes, out_n,
						        packets[0].offset, packets[0].size);
						return 1;
					}
					const size_t sz = packets[0].size;
					max_bytes = std::max(max_bytes, sz);
					const uint32_t sz32 = uint32_t(sz);
					if (fwrite(&sz32, 4, 1, f) != 1 || fwrite(scratch.data(), 1, sz, f) != sz)
					{
						fprintf(stderr, "error: write failed\n");
						return 1;
					}

					if (dec)
					{
						pyrowave_decoder_clear(dec); // sequence numbers jump between passes
						check(pyrowave_decoder_push_packet(dec, scratch.data(), sz), "decoder_push_packet");
						if (!pyrowave_decoder_decode_is_ready(dec, false))
						{
							fprintf(stderr, "error: frame %zu: decoder says the frame is incomplete\n", i);
							return 1;
						}
						id<MTLCommandBuffer> cmd = [queue commandBuffer];
						pyrowave_gpu_buffers bufs = {};
						for (int p = 0; p < 3; p++)
							bufs.planes[p] = (__bridge void *)planes[p];
						check(pyrowave_decoder_decode_gpu_buffer(dec, (__bridge void *)cmd, &bufs), "decode_gpu_buffer");
						[cmd commit];
						[cmd waitUntilCompleted];
						if (cmd.status != MTLCommandBufferStatusCompleted)
						{
							fprintf(stderr, "error: decode command buffer failed: %s\n",
							        cmd.error ? cmd.error.localizedDescription.UTF8String : "?");
							return 1;
						}
						const uint8_t *src[3] = { clip.y[i].data(), clip.cb[i].data(), clip.cr[i].data() };
						for (int p = 0; p < 3; p++)
						{
							const int pw = p ? clip.width / 2 : clip.width;
							const int ph = p ? clip.height / 2 : clip.height;
							std::vector<uint8_t> out(size_t(pw) * ph);
							[planes[p] getBytes:out.data() bytesPerRow:NSUInteger(pw)
							         fromRegion:MTLRegionMake2D(0, 0, NSUInteger(pw), NSUInteger(ph))
							        mipmapLevel:0];
							double v = psnr(src[p], out.data(), out.size());
							psnr_sum[p] += v;
							if (p == 0)
								psnr_min_y = std::min(psnr_min_y, v);
						}
					}
				}
			}
			fclose(f);
			const double nf = double(pixbufs.size());
			printf("wrote %s: %zu frames, largest %zu bytes, %zu over budget (overshoot)\n", path.c_str(),
			       pixbufs.size(), max_bytes, write_overshoots);
			if (dec)
				printf("Metal self-decode PSNR: Y %.2f dB (worst frame %.2f), Cb %.2f, Cr %.2f\n",
				       psnr_sum[0] / nf, psnr_min_y, psnr_sum[1] / nf, psnr_sum[2] / nf);
			char entry[2048];
			snprintf(entry, sizeof(entry),
			         "%s    {\"file\": \"%s\", \"mbps\": %g, \"budget_bytes\": %zu, \"frames\": %zu, "
			         "\"max_frame_bytes\": %zu, \"over_budget_frames\": %zu, "
			         "\"metal_selfcheck_psnr\": {\"y\": %.4f, \"cb\": %.4f, \"cr\": %.4f, \"min_y\": %.4f}}",
			         manifest_entries.empty() ? "" : ",\n", fname, mbps, budget, pixbufs.size(), max_bytes,
			         write_overshoots, dec ? psnr_sum[0] / nf : -1.0, dec ? psnr_sum[1] / nf : -1.0,
			         dec ? psnr_sum[2] / nf : -1.0, dec ? psnr_min_y : -1.0);
			manifest_entries += entry;

			// ---- Timing runs (no per-pass timestamps; GPU time from the bench hook) ----
			for (int m = 0; m < 2; m++)
			{
				const bool paced = m == 0;
				if ((paced && !opt.paced) || (!paced && !opt.burst))
					continue;
				RunResult rr;
				rr.mbps = mbps;
				rr.budget = budget;
				rr.mode = paced ? "paced" : "burst";
				std::vector<double> v_submit, v_ready, v_pack, v_total, v_gpu, v_bytes, v_packets;

				const int total_frames = opt.warmup + opt.frames;
				auto next_tick = Clock::now();
				auto run_start = next_tick;
				for (int i = 0; i < total_frames; i++)
				{
					if (i == opt.warmup)
						run_start = Clock::now();
					if (paced)
					{
						std::this_thread::sleep_until(next_tick);
						next_tick += period;
					}
					@autoreleasepool
					{
						pyrowave_gpu_input input = {};
						input.planes[0] = (void *)CVPixelBufferGetIOSurface(pixbufs[size_t(i) % pixbufs.size()]);
						auto t0 = Clock::now();
						check(pyrowave_encoder_encode_gpu(enc, &input, &rc), "pyrowave_encoder_encode_gpu");
						auto t1 = Clock::now();
						const size_t boundary = opt.mtu ? opt.mtu : huge_boundary;
						size_t n = 0;
						check(pyrowave_encoder_compute_num_packets(enc, boundary, &n), "compute_num_packets");
						auto t2 = Clock::now();
						const double gpu = last_gpu_ms(enc);
						// Untimed: overshoot and memory-safety check before packetize().
						const FrameCheck fc = check_frame(enc);
						if (!fc.safe)
							stop_unsafe(fc, mbps, budget);
						if (fc.frame_bytes > scratch.size())
							scratch.resize(fc.frame_bytes + 4096);
						if (packets.size() < n)
							packets.resize(n);
						size_t out_n = 0;
						auto t2b = Clock::now();
						check(pyrowave_encoder_packetize(enc, packets.data(), boundary, &out_n,
						                                 scratch.data(), scratch.size()), "packetize");
						auto t3 = Clock::now();
						if (i < opt.warmup)
							continue;
						size_t bytes = 0;
						for (size_t k = 0; k < out_n; k++)
						{
							bytes += packets[k].size;
							if (opt.mtu && packets[k].size > opt.mtu)
								rr.oversized_packets++;
						}
						if (fc.frame_bytes > budget)
							rr.overshoot_frames++;
						v_submit.push_back(ms_since(t0, t1));
						v_ready.push_back(ms_since(t0, t2));
						v_pack.push_back(ms_since(t2b, t3));
						v_total.push_back(v_ready.back() + v_pack.back());
						if (gpu >= 0)
							v_gpu.push_back(gpu);
						v_bytes.push_back(double(bytes));
						v_packets.push_back(double(out_n));
						char line[320];
						snprintf(line, sizeof(line), "%s,%s,%s,%g,%zu,%d,%.4f,%.4f,%.4f,%.4f,%.4f,%zu,%zu\n",
						         opt.label.c_str(), PW_BENCH_ENCODER_VARIANT, rr.mode.c_str(), mbps, budget,
						         i - opt.warmup, v_submit.back(), v_ready.back(), v_pack.back(), v_total.back(),
						         gpu, bytes, out_n);
						csv += line;
					}
				}
				rr.wall_s = ms_since(run_start, Clock::now()) / 1000.0;
				rr.submit_ms = stats_of(v_submit);
				rr.ready_ms = stats_of(v_ready);
				rr.packetize_ms = stats_of(v_pack);
				rr.total_ms = stats_of(v_total);
				rr.gpu_ms = stats_of(v_gpu);
				rr.bytes = stats_of(v_bytes);
				rr.packets = stats_of(v_packets);
				results.push_back(rr);
				printf("%-5s total(ms) min %.3f med %.3f p95 %.3f p99 %.3f max %.3f | packetize med %.3f | "
				       "GPU med %.3f p99 %.3f ms | %.0f packets/frame, %zu over MTU, %zu over budget | %.1f fps achieved\n",
				       rr.mode.c_str(), rr.total_ms.min, rr.total_ms.median, rr.total_ms.p95, rr.total_ms.p99,
				       rr.total_ms.max, rr.packetize_ms.median, rr.gpu_ms.n ? rr.gpu_ms.median : -1.0,
				       rr.gpu_ms.n ? rr.gpu_ms.p99 : -1.0, rr.packets.mean, rr.oversized_packets,
				       rr.overshoot_frames, double(opt.frames) / rr.wall_s);
			}
		}

		// ---- Optional per-pass GPU timestamp report: LAST, because once armed the
		// library keeps collecting for the rest of the process. ----
		std::string pass_report_json = "[]";
		if (opt.pass_report && !opt.mbps.empty())
		{
			double mbps = opt.mbps[0];
			for (double v : opt.mbps)
				if (v == 150)
					mbps = v;
			const size_t budget = size_t(mbps * 1e6 / 8.0 / double(opt.fps)) & ~size_t(3);
			pyrowave_rate_control rc = {};
			rc.maximum_bitstream_size = budget;
			printf("\n== per-pass GPU timestamps (separate, not part of the timings above): %g Mbit/s, 300 paced frames ==\n", mbps);
			g_quiet_messages = true;
			pyrowave_device_report_performance_stats(dev, on_message, nullptr, true); // arms and clears
			take_messages();
			g_quiet_messages = false;
			auto next_tick = Clock::now();
			for (int i = 0; i < 300; i++)
			{
				std::this_thread::sleep_until(next_tick);
				next_tick += period;
				@autoreleasepool
				{
					pyrowave_gpu_input input = {};
					input.planes[0] = (void *)CVPixelBufferGetIOSurface(pixbufs[size_t(i) % pixbufs.size()]);
					check(pyrowave_encoder_encode_gpu(enc, &input, &rc), "pyrowave_encoder_encode_gpu");
					size_t n = 0;
					check(pyrowave_encoder_compute_num_packets(enc, huge_boundary, &n), "compute_num_packets");
					if (!check_frame(enc).safe)
						stop_unsafe(check_frame(enc), mbps, budget);
				}
			}
			std::this_thread::sleep_for(std::chrono::milliseconds(100)); // let completion handlers land
			g_quiet_messages = true;
			pyrowave_device_report_performance_stats(dev, on_message, nullptr, false);
			auto msgs = take_messages();
			g_quiet_messages = false;
			pass_report_json = "[";
			for (size_t i = 0; i < msgs.size(); i++)
			{
				printf("  %s\n", msgs[i].c_str());
				pass_report_json += (i ? ", \"" : "\"") + jesc(msgs[i]) + "\"";
			}
			pass_report_json += "]";
		}

		// ---- Results ----
		struct utsname un;
		uname(&un);
		NSString *os = [[NSProcessInfo processInfo] operatingSystemVersionString];
		char head[4096];
		snprintf(head, sizeof(head),
		         "{\n  \"tool\": \"pw_metal_bench\",\n  \"label\": \"%s\",\n  \"encoder_variant\": \"%s\",\n"
		         "  \"bench_hooks\": %s,\n  \"source\": \"%s\",\n"
		         "  \"width\": %d,\n  \"height\": %d,\n  \"fps\": %d,\n  \"device\": \"%s\",\n"
		         "  \"os\": \"%s\",\n  \"machine\": \"%s\",\n  \"pyrowave_precision\": \"%s\",\n"
		         "  \"gpu_busy_before_pct\": %d,\n",
		         jesc(opt.label).c_str(), jesc(PW_BENCH_ENCODER_VARIANT).c_str(), kBenchHooks ? "true" : "false",
		         jesc(opt.input).c_str(), clip.width, clip.height, opt.fps,
		         jesc(mtl.name.UTF8String).c_str(), jesc(os.UTF8String).c_str(), un.machine,
		         getenv("PYROWAVE_PRECISION") ? getenv("PYROWAVE_PRECISION") : "default",
		         gpu_busy_before);
		std::string manifest = std::string(head) + "  \"encodes\": [\n" + manifest_entries + "\n  ]\n}\n";
		std::string mpath = opt.out_dir + "/manifest.json";
		FILE *mf = fopen(mpath.c_str(), "w");
		if (mf) { fputs(manifest.c_str(), mf); fclose(mf); }

		std::string cpath = opt.out_dir + "/timing.csv";
		FILE *cf = fopen(cpath.c_str(), "w");
		if (cf) { fputs(csv.c_str(), cf); fclose(cf); }

		std::string summary = std::string(head) + "  \"pass_report\": " + pass_report_json + ",\n  \"runs\": [\n";
		for (size_t i = 0; i < results.size(); i++)
		{
			auto &r = results[i];
			char b[320];
			snprintf(b, sizeof(b), "    {\"mbps\": %g, \"budget_bytes\": %zu, \"mode\": \"%s\", "
			         "\"oversized_packets\": %zu, \"overshoot_frames\": %zu, \"wall_s\": %.3f,\n",
			         r.mbps, r.budget, r.mode.c_str(), r.oversized_packets, r.overshoot_frames, r.wall_s);
			summary += b;
			summary += "     \"submit_ms\": " + stats_json(r.submit_ms) + ",\n";
			summary += "     \"ready_ms\": " + stats_json(r.ready_ms) + ",\n";
			summary += "     \"packetize_ms\": " + stats_json(r.packetize_ms) + ",\n";
			summary += "     \"total_ms\": " + stats_json(r.total_ms) + ",\n";
			summary += "     \"gpu_ms\": " + stats_json(r.gpu_ms) + ",\n";
			summary += "     \"bytes\": " + stats_json(r.bytes) + ",\n";
			summary += "     \"packets\": " + stats_json(r.packets) + "}";
			summary += i + 1 < results.size() ? ",\n" : "\n";
		}
		summary += "  ]\n}\n";
		std::string spath = opt.out_dir + "/summary.json";
		FILE *sf = fopen(spath.c_str(), "w");
		if (sf) { fputs(summary.c_str(), sf); fclose(sf); }

		printf("\nencoder variant: %s\n", PW_BENCH_ENCODER_VARIANT);
		printf("%-7s %-6s %-23s %-9s %-9s %-9s %-11s %s\n", "Mbit/s", "mode", "total ms: median", "p95",
		       "p99", "max", "GPU med ms", "over budget");
		for (auto &r : results)
			printf("%-7g %-6s %-23.3f %-9.3f %-9.3f %-9.3f %-11.3f %zu\n", r.mbps, r.mode.c_str(),
			       r.total_ms.median, r.total_ms.p95, r.total_ms.p99, r.total_ms.max,
			       r.gpu_ms.n ? r.gpu_ms.median : -1.0, r.overshoot_frames);
		printf("(total ms = encode submit until the frame is packetized on the CPU, per frame, after %d warm-up\n"
		       " frames; a %d fps frame is %.2f ms. GPU ms = encode command buffer GPU time, -1 if unavailable)\n",
		       opt.warmup, opt.fps, 1000.0 / opt.fps);
		printf("wrote %s, %s, %s\n", mpath.c_str(), cpath.c_str(), spath.c_str());
		printf("Label: %s. Was the GPU otherwise idle? Record that next to these numbers.\n", opt.label.c_str());

		if (dec)
			pyrowave_decoder_destroy(dec);
		pyrowave_encoder_destroy(enc);
		pyrowave_device_destroy(dev);
		for (auto pb : pixbufs)
			CVPixelBufferRelease(pb);
	}
	return 0;
}
