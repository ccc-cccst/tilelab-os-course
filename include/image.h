#pragma once
#include "common.h"
namespace oslab {
enum class Operation : uint32_t { GRAY = 0, INVERT = 1, BLUR = 2 };
struct Image {
    uint32_t width = 0, height = 0;
    Bytes pixels;
};
struct Rect {
    uint32_t x = 0, y = 0, w = 0, h = 0;
};
Image decode_image(const Bytes &encoded);
Bytes encode_bmp(const Image &image);
Bytes encode_ppm(const Image &image);
Image halo(const Image &image, Rect rect, uint32_t radius);
Image process(const Image &input, Operation op, uint32_t radius = 0);
Image serial(const Image &input, Operation op);
Operation parse_operation(const std::string &name);
const char *operation_name(Operation op);
} // namespace oslab
