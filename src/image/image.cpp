#include "image.h"
#include <algorithm>
#include <cctype>
#include <cstring>
#include <limits>
namespace oslab {
Image decode_compressed(const Bytes &encoded);
namespace {
uint16_t get16(const Bytes &b, size_t o) {
    if (o + 2 > b.size())
        throw Error(22, "truncated BMP");
    return b[o] | uint16_t(b[o + 1]) << 8;
}
uint32_t get32(const Bytes &b, size_t o) { return get16(b, o) | uint32_t(get16(b, o + 2)) << 16; }
void set16(Bytes &b, size_t o, uint16_t v) {
    b[o] = v & 255;
    b[o + 1] = v >> 8;
}
void set32(Bytes &b, size_t o, uint32_t v) {
    set16(b, o, v & 65535);
    set16(b, o + 2, v >> 16);
}
void dimensions(uint32_t w, uint32_t h) {
    if (!w || !h || w > 8192 || h > 8192 || uint64_t(w) * h > 24 * 1024 * 1024)
        throw Error(22, "image dimensions exceed limit");
}
} // namespace
Image decode_image(const Bytes &b) {
    Image im;
    if (b.size() >= 2 && b[0] == 'P' && b[1] == '6') {
        size_t o = 2;
        auto token = [&]() {
            for (;;) {
                while (o < b.size() && std::isspace(b[o]))
                    ++o;
                if (o < b.size() && b[o] == '#') {
                    while (o < b.size() && b[o] != '\n')
                        ++o;
                } else
                    break;
            }
            uint64_t v = 0;
            size_t start = o;
            while (o < b.size() && std::isdigit(b[o])) {
                v = v * 10 + (b[o++] - '0');
                if (v > 100000000)
                    throw Error(22, "PPM integer overflow");
            }
            if (start == o)
                throw Error(22, "invalid PPM header");
            return uint32_t(v);
        };
        im.width = token();
        im.height = token();
        uint32_t max = token();
        dimensions(im.width, im.height);
        if (max != 255 || o >= b.size() || !std::isspace(b[o]))
            throw Error(22, "PPM requires RGB8");
        if (b[o] == '\r' && o + 1 < b.size() && b[o + 1] == '\n')
            o += 2;
        else
            ++o;
        size_t n = size_t(im.width) * im.height * 3;
        if (b.size() - o != n)
            throw Error(22, "PPM payload length mismatch");
        im.pixels.assign(b.begin() + o, b.end());
    } else if (b.size() >= 54 && b[0] == 'B' && b[1] == 'M') {
        uint32_t off = get32(b, 10), dib = get32(b, 14), w = get32(b, 18);
        int32_t h = int32_t(get32(b, 22));
        if (dib < 40 || get16(b, 26) != 1 || get16(b, 28) != 24 || get32(b, 30) != 0 ||
            h == std::numeric_limits<int32_t>::min())
            throw Error(22, "only uncompressed 24-bit BMP is supported");
        im.width = w;
        im.height = uint32_t(h < 0 ? -h : h);
        dimensions(im.width, im.height);
        size_t stride = (size_t(w) * 3 + 3) & ~size_t(3);
        if (off < 54 || uint64_t(off) + stride * im.height > b.size())
            throw Error(22, "truncated BMP pixels");
        im.pixels.resize(size_t(w) * im.height * 3);
        for (uint32_t y = 0; y < im.height; ++y)
            for (uint32_t x = 0; x < w; ++x)
                for (uint32_t c = 0; c < 3; ++c)
                    im.pixels[(size_t(y) * w + x) * 3 + c] =
                        b[off + size_t(h < 0 ? y : im.height - 1 - y) * stride + x * 3 + 2 - c];
    } else if ((b.size() >= 8 && b[0] == 137 && b[1] == 'P' && b[2] == 'N' && b[3] == 'G') ||
               (b.size() >= 3 && b[0] == 255 && b[1] == 216 && b[2] == 255))
        return decode_compressed(b);
    else
        throw Error(22, "upload PNG, JPEG, BMP or PPM");
    return im;
}
Bytes encode_bmp(const Image &im) {
    dimensions(im.width, im.height);
    size_t stride = (size_t(im.width) * 3 + 3) & ~size_t(3);
    Bytes b(54 + stride * im.height);
    b[0] = 'B';
    b[1] = 'M';
    set32(b, 2, b.size());
    set32(b, 10, 54);
    set32(b, 14, 40);
    set32(b, 18, im.width);
    set32(b, 22, im.height);
    set16(b, 26, 1);
    set16(b, 28, 24);
    set32(b, 34, stride * im.height);
    for (uint32_t y = 0; y < im.height; ++y)
        for (uint32_t x = 0; x < im.width; ++x)
            for (uint32_t c = 0; c < 3; ++c)
                b[54 + size_t(im.height - 1 - y) * stride + x * 3 + 2 - c] =
                    im.pixels[(size_t(y) * im.width + x) * 3 + c];
    return b;
}
Bytes encode_ppm(const Image &im) {
    std::string h = "P6\n" + std::to_string(im.width) + " " + std::to_string(im.height) + "\n255\n";
    Bytes b(h.begin(), h.end());
    b.insert(b.end(), im.pixels.begin(), im.pixels.end());
    return b;
}
Image halo(const Image &im, Rect r, uint32_t radius) {
    Image out{r.w + 2 * radius, r.h + 2 * radius, {}};
    out.pixels.resize(size_t(out.width) * out.height * 3);
    for (uint32_t y = 0; y < out.height; ++y)
        for (uint32_t x = 0; x < out.width; ++x) {
            int sx = std::clamp(int(r.x) + int(x) - int(radius), 0, int(im.width) - 1),
                sy = std::clamp(int(r.y) + int(y) - int(radius), 0, int(im.height) - 1);
            std::memcpy(&out.pixels[(size_t(y) * out.width + x) * 3],
                        &im.pixels[(size_t(sy) * im.width + sx) * 3], 3);
        }
    return out;
}
Image process(const Image &in, Operation op, uint32_t radius) {
    if (op != Operation::GRAY && op != Operation::INVERT && op != Operation::BLUR)
        throw Error(22, "unknown operation");
    if ((op == Operation::BLUR && radius != 2) || (op != Operation::BLUR && radius != 0) ||
        in.width <= 2 * radius || in.height <= 2 * radius ||
        in.pixels.size() != size_t(in.width) * in.height * 3)
        throw Error(22, "invalid tile halo");
    Image out{in.width - 2 * radius, in.height - 2 * radius, {}};
    out.pixels.resize(size_t(out.width) * out.height * 3);
    const int k[5] = {1, 4, 6, 4, 1};
    for (uint32_t y = 0; y < out.height; ++y)
        for (uint32_t x = 0; x < out.width; ++x) {
            size_t dst = (size_t(y) * out.width + x) * 3, src = (size_t(y) * in.width + x) * 3;
            if (op == Operation::GRAY) {
                uint8_t v = (299u * in.pixels[src] + 587u * in.pixels[src + 1] +
                             114u * in.pixels[src + 2] + 500) /
                            1000;
                out.pixels[dst] = out.pixels[dst + 1] = out.pixels[dst + 2] = v;
            } else if (op == Operation::INVERT)
                for (int c = 0; c < 3; ++c)
                    out.pixels[dst + c] = 255 - in.pixels[src + c];
            else
                for (int c = 0; c < 3; ++c) {
                    uint32_t sum = 0;
                    for (int dy = 0; dy < 5; ++dy)
                        for (int dx = 0; dx < 5; ++dx)
                            sum += k[dy] * k[dx] *
                                   in.pixels[(size_t(y + dy) * in.width + x + dx) * 3 + c];
                    out.pixels[dst + c] = (sum + 128) / 256;
                }
        }
    return out;
}
Image serial(const Image &im, Operation op) {
    uint32_t r = op == Operation::BLUR ? 2 : 0;
    return process(halo(im, {0, 0, im.width, im.height}, r), op, r);
}
Operation parse_operation(const std::string &s) {
    if (s == "gray")
        return Operation::GRAY;
    if (s == "invert")
        return Operation::INVERT;
    if (s == "blur")
        return Operation::BLUR;
    throw Error(22, "operation must be gray, invert or blur");
}
const char *operation_name(Operation op) {
    switch (op) {
    case Operation::GRAY:
        return "gray";
    case Operation::INVERT:
        return "invert";
    case Operation::BLUR:
        return "blur";
    }
    return "invalid";
}
} // namespace oslab
