#include "image.h"
#include <climits>
#include <memory>
#define STBI_ONLY_PNG
#define STBI_ONLY_JPEG
#define STBI_NO_STDIO
#define STBI_NO_HDR
#define STBI_NO_LINEAR
#define STBI_MAX_DIMENSIONS 8192
#define STB_IMAGE_IMPLEMENTATION
#include "../../third_party/stb_image.h"
namespace oslab {
Image decode_compressed(const Bytes &bytes) {
    if (bytes.size() > INT_MAX)
        throw Error(22, "encoded image too large");
    int w = 0, h = 0, channels = 0;
    if (!stbi_info_from_memory(bytes.data(), int(bytes.size()), &w, &h, &channels) || w <= 0 ||
        h <= 0 || w > 8192 || h > 8192 || uint64_t(w) * h > 24 * 1024 * 1024)
        throw Error(22, "invalid PNG/JPEG or dimensions exceed limit");
    std::unique_ptr<stbi_uc, decltype(&stbi_image_free)> pixels(
        stbi_load_from_memory(bytes.data(), int(bytes.size()), &w, &h, &channels, 3),
        stbi_image_free);
    if (!pixels)
        throw Error(22, "invalid or truncated PNG/JPEG pixels");
    return {uint32_t(w), uint32_t(h), Bytes(pixels.get(), pixels.get() + size_t(w) * h * 3)};
}
} // namespace oslab
