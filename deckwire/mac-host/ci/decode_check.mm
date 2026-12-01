// decode_check.mm: decode PyroWave access units with upstream's own Metal DECODER and compare
// them with the picture that went in. CI and owner tool for deckwire's mac-host; not part of
// the Punktfunk patch series.
//
// The Mac host's smoke test (pf-encode, `a_420f_buffer_encodes_into_an_au_the_deck_reads`)
// writes, when DECKWIRE_PYROWAVE_DUMP=<dir> is set, each frame's input as `in-<n>.nv12`
// (Y plane, then interleaved CbCr, no padding) and its access unit as `au-<n>.bin` (the raw
// PyroWave bitstream: the dense AU, or the chunked AU with its windows removed). This tool
// decodes every `au-<n>.bin` that has an `in-<n>.nv12` beside it and prints PSNR per plane,
// plus Cb and Cr compared against the swapped input planes. A swapped, shifted or wrong
// plane shows as a PSNR far below the floor.
//
//   decode_check <dir> <width> <height> <min luma dB> <min chroma dB>
//   decode_check --p010 <dir> <width> <height> <min luma dB> <min chroma dB>
//       the HDR smoke test's dump (`<dir>/hdr`): `in-<n>.p010` holds little-endian 16-bit
//       words, 10-bit codes in the high bits. Decodes to r16Unorm, PSNR on 10-bit codes.
//   decode_check --yuv444 <dir> <width> <height> <min luma dB> <min chroma dB>
//       the 4:4:4 smoke test's dump (`<dir>/444`): `in-<n>.yuv444` holds full-size Y', Cb and
//       Cr planes, one after another. Decodes at 4:4:4.
//   decode_check --stream <file> [max frames] [window bytes]
//       a concatenated PyroWave stream (a client dump, e.g. punktfunk-probe --out): counts the
//       frames that parse and decode. With [window bytes], the AUs are Punktfunk's
//       datagram-aligned windows (the host log's `shard_payload`), removed first.
//
// Built by build-decode-check.sh against upstream metal/ at the pin (decoder included).
// The decoder is upstream's Metal port, not the Deck's Vulkan decoder: same bitstream, same
// shaders transpiled, different runtime.

#import <Foundation/Foundation.h>
#import <Metal/Metal.h>

#include "pyrowave_metal.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

namespace
{
void log_cb(void *, const char *msg)
{
	fprintf(stderr, "pyrowave: %s\n", msg);
}

bool read_file(const std::string &path, std::vector<uint8_t> &out)
{
	FILE *f = fopen(path.c_str(), "rb");
	if (!f)
		return false;
	fseek(f, 0, SEEK_END);
	long n = ftell(f);
	fseek(f, 0, SEEK_SET);
	out.resize(size_t(n > 0 ? n : 0));
	bool ok = n <= 0 || fread(out.data(), 1, out.size(), f) == out.size();
	fclose(f);
	return ok;
}

double psnr(const uint8_t *a, const uint8_t *b, size_t n, size_t stride_b = 1)
{
	double sse = 0.0;
	for (size_t i = 0; i < n; i++)
	{
		double d = double(a[i]) - double(b[i * stride_b]);
		sse += d * d;
	}
	if (sse == 0.0)
		return 99.0;
	return 10.0 * std::log10(255.0 * 255.0 / (sse / double(n)));
}

// `a` is the decoder's r16Unorm output, `b` the P010 input; both compared as 10-bit codes.
double psnr10(const uint16_t *a, const uint16_t *b, size_t n, size_t stride_b = 1)
{
	double sse = 0.0;
	for (size_t i = 0; i < n; i++)
	{
		double d = std::round(double(a[i]) * 1023.0 / 65535.0) - double(b[i * stride_b] >> 6);
		sse += d * d;
	}
	if (sse == 0.0)
		return 99.0;
	return 10.0 * std::log10(1023.0 * 1023.0 / (sse / double(n)));
}

struct Decoder
{
	id<MTLDevice> mtl = nil;
	id<MTLCommandQueue> queue = nil;
	pyrowave_device dev = nullptr;
	pyrowave_decoder dec = nullptr;
	id<MTLTexture> planes[3] = {};
	id<MTLBuffer> readback[3] = {};
	int w = 0, h = 0;
	size_t sample = 1;

	bool init(int width, int height, bool sixteen = false, bool c444 = false)
	{
		w = width;
		h = height;
		sample = sixteen ? 2 : 1;
		mtl = MTLCreateSystemDefaultDevice();
		if (!mtl)
		{
			fprintf(stderr, "error: no Metal device\n");
			return false;
		}
		queue = [mtl newCommandQueue];
		pyrowave_device_create_info info = {};
		info.mtl_device = (__bridge void *)mtl;
		info.message_callback = log_cb;
		pyrowave_result r = pyrowave_device_create(&info, &dev);
		if (r != PYROWAVE_SUCCESS)
		{
			fprintf(stderr, "error: pyrowave_device_create: %s\n", pyrowave_result_to_string(r));
			return false;
		}
		pyrowave_decoder_create_info dinfo = {};
		dinfo.device = dev;
		dinfo.width = w;
		dinfo.height = h;
		dinfo.chroma = c444 ? PYROWAVE_CHROMA_SUBSAMPLING_444 : PYROWAVE_CHROMA_SUBSAMPLING_420;
		r = pyrowave_decoder_create(&dinfo, &dec);
		if (r != PYROWAVE_SUCCESS)
		{
			fprintf(stderr, "error: pyrowave_decoder_create: %s\n", pyrowave_result_to_string(r));
			return false;
		}
		for (int i = 0; i < 3; i++)
		{
			int pw = i && !c444 ? w / 2 : w, ph = i && !c444 ? h / 2 : h;
			MTLTextureDescriptor *d = [MTLTextureDescriptor
					texture2DDescriptorWithPixelFormat:sixteen ? MTLPixelFormatR16Unorm : MTLPixelFormatR8Unorm
					                             width:NSUInteger(pw)
					                            height:NSUInteger(ph)
					                         mipmapped:NO];
			d.usage = MTLTextureUsageShaderWrite | MTLTextureUsageShaderRead;
			d.storageMode = MTLStorageModePrivate;
			planes[i] = [mtl newTextureWithDescriptor:d];
			readback[i] = [mtl newBufferWithLength:NSUInteger(size_t(pw * ph) * sample)
			                                options:MTLResourceStorageModeShared];
			if (!planes[i] || !readback[i])
			{
				fprintf(stderr, "error: cannot allocate plane %d\n", i);
				return false;
			}
		}
		return true;
	}

	// Push one frame's packets and decode it; the planes land in `readback`.
	bool decode(const uint8_t *data, size_t size, bool &complete)
	{
		@autoreleasepool
		{
			pyrowave_result r = pyrowave_decoder_push_packet(dec, data, size);
			if (r != PYROWAVE_SUCCESS)
			{
				fprintf(stderr, "error: push_packet: %s\n", pyrowave_result_to_string(r));
				return false;
			}
			complete = pyrowave_decoder_decode_is_ready(dec, false);
			if (!complete && !pyrowave_decoder_decode_is_ready(dec, true))
			{
				fprintf(stderr, "error: the frame is not decodable, not even partially\n");
				return false;
			}
			id<MTLCommandBuffer> cmd = [queue commandBuffer];
			pyrowave_gpu_buffers bufs = {};
			for (int i = 0; i < 3; i++)
				bufs.planes[i] = (__bridge void *)planes[i];
			r = pyrowave_decoder_decode_gpu_buffer(dec, (__bridge void *)cmd, &bufs);
			if (r != PYROWAVE_SUCCESS)
			{
				fprintf(stderr, "error: decode_gpu_buffer: %s\n", pyrowave_result_to_string(r));
				return false;
			}
			id<MTLBlitCommandEncoder> blit = [cmd blitCommandEncoder];
			for (int i = 0; i < 3; i++)
			{
				NSUInteger pw = planes[i].width, ph = planes[i].height;
				[blit copyFromTexture:planes[i]
				          sourceSlice:0
				          sourceLevel:0
				         sourceOrigin:MTLOriginMake(0, 0, 0)
				           sourceSize:MTLSizeMake(pw, ph, 1)
				             toBuffer:readback[i]
				    destinationOffset:0
				destinationBytesPerRow:pw * sample
				destinationBytesPerImage:pw * ph * sample];
			}
			[blit endEncoding];
			[cmd commit];
			[cmd waitUntilCompleted];
			if (cmd.status != MTLCommandBufferStatusCompleted)
			{
				fprintf(stderr, "error: the decode command buffer failed: %s\n",
				        cmd.error ? cmd.error.localizedDescription.UTF8String : "no error object");
				return false;
			}
			return true;
		}
	}

	const uint8_t *plane(int i) const
	{
		return static_cast<const uint8_t *>(readback[i].contents);
	}

	const uint16_t *plane16(int i) const
	{
		return static_cast<const uint16_t *>(readback[i].contents);
	}

	~Decoder()
	{
		if (dec)
			pyrowave_decoder_destroy(dec);
		if (dev)
			pyrowave_device_destroy(dev);
	}
};

enum class Layout
{
	Nv12,
	P010,
	Yuv444,
};

int check_dir(const char *dir, int w, int h, double min_luma, double min_chroma, Layout layout)
{
	const bool p010 = layout == Layout::P010, c444 = layout == Layout::Yuv444;
	Decoder d;
	if (!d.init(w, h, p010, c444))
		return 1;
	const size_t luma = size_t(w) * size_t(h), chroma = c444 ? luma : luma / 4;
	const size_t sample = p010 ? 2 : 1;
	const std::string ext = p010 ? ".p010" : c444 ? ".yuv444" : ".nv12";
	int frames = 0, failures = 0;
	for (int n = 0; n < 1000; n++)
	{
		std::vector<uint8_t> au, in;
		const std::string base = std::string(dir) + "/";
		if (!read_file(base + "au-" + std::to_string(n) + ".bin", au))
			continue;
		if (!read_file(base + "in-" + std::to_string(n) + ext, in) || in.size() != (luma + 2 * chroma) * sample)
		{
			fprintf(stderr, "error: frame %d: in-%d%s is missing or not %zu bytes\n", n, n, ext.c_str(),
			        (luma + 2 * chroma) * sample);
			failures++;
			continue;
		}
		bool complete = false;
		if (!d.decode(au.data(), au.size(), complete))
		{
			failures++;
			continue;
		}
		frames++;
		double y, cb, cr, cb_swapped, cr_swapped;
		if (p010)
		{
			std::vector<uint16_t> words(in.size() / 2);
			for (size_t k = 0; k < words.size(); k++)
				words[k] = uint16_t(in[2 * k] | in[2 * k + 1] << 8);
			const uint16_t *u_in = words.data() + luma, *v_in = words.data() + luma + 1;
			y = psnr10(d.plane16(0), words.data(), luma);
			cb = psnr10(d.plane16(1), u_in, chroma, 2);
			cr = psnr10(d.plane16(2), v_in, chroma, 2);
			cb_swapped = psnr10(d.plane16(1), v_in, chroma, 2);
			cr_swapped = psnr10(d.plane16(2), u_in, chroma, 2);
		}
		else if (c444)
		{
			const uint8_t *u_in = in.data() + luma, *v_in = in.data() + 2 * luma;
			y = psnr(d.plane(0), in.data(), luma);
			cb = psnr(d.plane(1), u_in, chroma);
			cr = psnr(d.plane(2), v_in, chroma);
			cb_swapped = psnr(d.plane(1), v_in, chroma);
			cr_swapped = psnr(d.plane(2), u_in, chroma);
		}
		else
		{
			const uint8_t *u_in = in.data() + luma, *v_in = in.data() + luma + 1;
			y = psnr(d.plane(0), in.data(), luma);
			cb = psnr(d.plane(1), u_in, chroma, 2);
			cr = psnr(d.plane(2), v_in, chroma, 2);
			cb_swapped = psnr(d.plane(1), v_in, chroma, 2);
			cr_swapped = psnr(d.plane(2), u_in, chroma, 2);
		}
		printf("frame %d: %zu B%s, PSNR Y %.2f dB, Cb %.2f dB, Cr %.2f dB "
		       "(against swapped input: Cb %.2f dB, Cr %.2f dB)\n",
		       n, au.size(), complete ? "" : " (partial)", y, cb, cr, cb_swapped, cr_swapped);
		if (!complete)
		{
			fprintf(stderr, "error: frame %d: the decoder reports missing packets\n", n);
			failures++;
		}
		if (y < min_luma || cb < min_chroma || cr < min_chroma)
		{
			fprintf(stderr, "error: frame %d: below the floor (luma %.1f dB, chroma %.1f dB)\n", n, min_luma,
			        min_chroma);
			failures++;
		}
	}
	printf("%d frames decoded, %d failures\n", frames, failures);
	if (frames == 0)
	{
		fprintf(stderr, "error: no au-<n>.bin with an in-<n>%s in %s\n", ext.c_str(), dir);
		return 1;
	}
	return failures ? 1 : 0;
}

uint32_t le32(const uint8_t *p)
{
	return uint32_t(p[0]) | uint32_t(p[1]) << 8 | uint32_t(p[2]) << 16 | uint32_t(p[3]) << 24;
}

// Punktfunk's datagram-aligned AU layout (pf-encode-core pyrowave_wire.rs, `unwindow`): whole
// `window`-byte windows, each a 4-byte prefix (used bytes, kind; little-endian u16s) and a body.
// Kind 0 packs whole packets; 1, 2, 3 are the first, middle and last piece of one large packet.
bool unwindow(const std::vector<uint8_t> &in, size_t window, std::vector<uint8_t> &out)
{
	if (window <= 4 || in.size() % window != 0)
	{
		fprintf(stderr, "error: %zu bytes are not whole %zu-byte windows\n", in.size(), window);
		return false;
	}
	std::vector<uint8_t> frag;
	bool in_frag = false;
	for (size_t off = 0; off < in.size(); off += window)
	{
		const uint8_t *w = &in[off];
		size_t used = size_t(w[0] | w[1] << 8);
		unsigned kind = unsigned(w[2] | w[3] << 8);
		if (4 + used > window)
		{
			fprintf(stderr, "error: window at byte %zu overruns (used %zu)\n", off, used);
			return false;
		}
		const uint8_t *body = w + 4;
		if (kind == 0 && !in_frag)
			out.insert(out.end(), body, body + used);
		else if (kind == 1 && !in_frag)
		{
			frag.assign(body, body + used);
			in_frag = true;
		}
		else if (kind == 2 && in_frag)
			frag.insert(frag.end(), body, body + used);
		else if (kind == 3 && in_frag)
		{
			out.insert(out.end(), frag.begin(), frag.end());
			out.insert(out.end(), body, body + used);
			in_frag = false;
		}
		else
		{
			fprintf(stderr, "error: window at byte %zu: kind %u out of place\n", off, kind);
			return false;
		}
	}
	return !in_frag;
}

// A concatenated stream: walk the packets, cut a frame at each start-of-frame header.
int check_stream(const char *path, int max_frames, size_t window)
{
	std::vector<uint8_t> s;
	if (!read_file(path, s) || s.size() < 8)
	{
		fprintf(stderr, "error: cannot read %s, or it is empty\n", path);
		return 1;
	}
	if (window)
	{
		std::vector<uint8_t> packets;
		if (!unwindow(s, window, packets))
			return 1;
		printf("%s: %zu bytes in %zu-byte windows, %zu bytes of packets\n", path, s.size(), window,
		       packets.size());
		s.swap(packets);
	}
	std::vector<size_t> starts;
	size_t off = 0;
	while (off + 8 <= s.size())
	{
		uint32_t w0 = le32(&s[off]);
		size_t len;
		if (w0 >> 31)
		{
			starts.push_back(off);
			len = 8;
		}
		else
		{
			len = size_t((w0 >> 16) & 0xfff) * 4;
			if (len < 8)
			{
				fprintf(stderr, "error: a packet at byte %zu claims %zu bytes\n", off, len);
				return 1;
			}
		}
		off += len;
	}
	if (starts.empty())
	{
		fprintf(stderr, "error: no start-of-frame header in %s\n", path);
		return 1;
	}
	uint32_t w0 = le32(&s[starts[0]]);
	int w = int(w0 & 0x3fff) + 1, h = int((w0 >> 14) & 0x3fff) + 1;
	printf("%s: %zu bytes, %zu frames, %dx%d\n", path, s.size(), starts.size(), w, h);
	Decoder d;
	if (!d.init(w, h))
		return 1;
	int decoded = 0, partial = 0;
	for (size_t i = 0; i < starts.size() && int(i) < max_frames; i++)
	{
		size_t end = i + 1 < starts.size() ? starts[i + 1] : std::min(off, s.size());
		bool complete = false;
		if (!d.decode(&s[starts[i]], end - starts[i], complete))
			return 1;
		decoded++;
		partial += complete ? 0 : 1;
		if (i == 0)
		{
			const uint8_t *y = d.plane(0);
			const size_t n = size_t(w) * size_t(h);
			double sum = 0.0;
			uint8_t lo = 255, hi = 0;
			for (size_t k = 0; k < n; k++)
			{
				sum += y[k];
				lo = std::min(lo, y[k]);
				hi = std::max(hi, y[k]);
			}
			printf("first frame's luma: min %u, max %u, mean %.1f\n", lo, hi, sum / double(n));
			// The first frame's luma, as a PGM, for a person to look at.
			std::string pgm = std::string(path) + ".frame0.pgm";
			if (FILE *f = fopen(pgm.c_str(), "wb"))
			{
				fprintf(f, "P5\n%d %d\n255\n", w, h);
				fwrite(d.plane(0), 1, size_t(w) * size_t(h), f);
				fclose(f);
				printf("first frame's luma: %s\n", pgm.c_str());
			}
		}
	}
	printf("%d frames decoded, %d of them partial\n", decoded, partial);
	return decoded > 0 && partial == 0 ? 0 : 1;
}
} // namespace

int main(int argc, char **argv)
{
	@autoreleasepool
	{
		if (argc >= 3 && strcmp(argv[1], "--stream") == 0)
			return check_stream(argv[2], argc >= 4 ? atoi(argv[3]) : 1000000,
			                    argc >= 5 ? size_t(atoi(argv[4])) : 0);
		Layout layout = Layout::Nv12;
		if (argc == 7 && strcmp(argv[1], "--p010") == 0)
			layout = Layout::P010;
		else if (argc == 7 && strcmp(argv[1], "--yuv444") == 0)
			layout = Layout::Yuv444;
		else if (argc != 6)
		{
			fprintf(stderr, "usage: %s [--p010 | --yuv444] <dir> <width> <height> <min luma dB> <min chroma dB>\n"
			                "       %s --stream <file> [max frames] [window bytes]\n", argv[0], argv[0]);
			return 2;
		}
		char **a = argv + (argc == 7 ? 1 : 0);
		return check_dir(a[1], atoi(a[2]), atoi(a[3]), atof(a[4]), atof(a[5]), layout);
	}
}
