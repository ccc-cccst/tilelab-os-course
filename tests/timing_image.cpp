#include "fs.h"
#include <iomanip>
#include <iostream>
#include <sstream>
using namespace oslab;
int main(int argc, char **argv) {
    try {
        if (argc != 4)
            throw Error(EINVAL, "timing_image MODE IMAGE JOB");
        FileSystem fs(argv[2]);
        const std::string path = "/jobs/job_" + std::string(argv[3]) + "/job.meta";
        auto bytes = fs.read(path);
        std::string text(bytes.begin(), bytes.end()), mode = argv[1];
        if (mode == "legacy") {
            std::istringstream input(text);
            std::ostringstream out;
            std::string magic, owner, status, error;
            uint64_t id;
            uint32_t op, high, w, h;
            input >> magic >> id >> std::quoted(owner) >> op >> high >> w >> h;
            if (magic != "OSJOB3")
                throw Error(EINVAL, "new metadata expected");
            auto stamp = [&] {
                uint64_t wall, mono;
                std::string boot;
                input >> wall >> mono >> std::quoted(boot);
                return mono;
            };
            (void)stamp();
            (void)stamp();
            input >> std::quoted(status) >> std::quoted(error);
            const uint64_t old_start = 9000000000ULL;
            out << "OSJOB2 " << id << ' ' << std::quoted(owner) << ' ' << op << ' ' << high << ' '
                << w << ' ' << h << ' ' << old_start << ' '
                << (status == "COMPLETED" ? old_start - 1000 : 0) << ' ' << std::quoted(status)
                << ' ' << std::quoted(error) << '\n';
            for (uint32_t tile = 0; tile < ((w + 127) / 128) * ((h + 127) / 128); ++tile) {
                uint32_t tid, retries, next;
                size_t count;
                input >> tid >> retries >> next >> count;
                out << tid << ' ' << retries << ' ' << next << ' ' << count << '\n';
                for (size_t k = 0; k < count; ++k) {
                    uint32_t aid;
                    int pid;
                    std::string outcome;
                    input >> aid >> pid;
                    (void)stamp();
                    (void)stamp();
                    input >> std::quoted(outcome);
                    out << aid << ' ' << pid << ' ' << old_start << ' '
                        << (outcome == "RUNNING" ? 0 : old_start - 500) << ' '
                        << std::quoted(outcome) << '\n';
                }
            }
            if (!input)
                throw Error(EINVAL, "metadata parse failure");
            text = out.str();
        } else if (mode == "foreign_boot") {
            std::string from = kernel_boot_id(), to = "00000000-0000-0000-0000-000000000001";
            for (size_t pos = 0; (pos = text.find(from, pos)) != std::string::npos;
                 pos += to.size())
                text.replace(pos, from.size(), to);
        } else if (mode == "read") {
            std::cout << text;
            return 0;
        } else
            throw Error(EINVAL, "unknown timing mutation");
        fs.put_metadata(path, Bytes(text.begin(), text.end()));
        if (!fs.check().ok)
            throw Error(EIO, "timing fixture fsck failed");
        std::cout << "{\"ok\":true}\n";
    } catch (const std::exception &e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
