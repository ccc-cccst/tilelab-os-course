#include "fs.h"
#include <iostream>
using namespace oslab;
int main(int argc, char **argv) {
    try {
        if (argc != 4)
            return 2;
        std::string mode = argv[1];
        FileSystem fs(argv[2], 2, std::stoul(argv[3]));
        if (mode == "init") {
            fs.mkdirs("/jobs/job_1/tiles");
            fs.put("/keep", Bytes(9000, 42));
            fs.put("/jobs/job_1/job.meta", Bytes{'o'});
            for (int i = 0; i < 4; ++i)
                fs.put("/jobs/job_1/tiles/" + std::to_string(i), Bytes(6000, 7));
        } else if (mode == "delete")
            fs.remove_tree("/jobs/job_1");
        else if (mode == "full-delete")
            fs.remove_tree("/d");
        else if (mode == "group") {
            std::vector<std::pair<std::string, Bytes>> files;
            for (int i = 0; i < 4; ++i)
                files.push_back({"/jobs/job_1/tiles/" + std::to_string(i), Bytes(6000, 9)});
            files.push_back({"/jobs/job_1/job.meta", Bytes{'n'}});
            fs.put_many(files);
        } else if (mode == "verify") {
            if (fs.read("/keep") != Bytes(9000, 42))
                return 3;
            if (fs.exists("/jobs/job_1")) {
                auto meta = fs.read("/jobs/job_1/job.meta");
                if (meta != Bytes{'o'} && meta != Bytes{'n'})
                    return 4;
                for (int i = 0; i < 4; ++i)
                    if (fs.read("/jobs/job_1/tiles/" + std::to_string(i)) !=
                        Bytes(6000, meta[0] == 'o' ? 7 : 9))
                        return 5;
                std::cout << (meta[0] == 'o' ? "old" : "new");
            } else
                std::cout << "deleted";
        } else if (mode != "empty")
            return 6;
        if (!fs.check().ok)
            return 7;
        return 0;
    } catch (const std::exception &e) {
        std::cerr << e.what();
        return 1;
    }
}
