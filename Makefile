CXX ?= g++
CPPFLAGS := -Iinclude -D_GNU_SOURCE
CXXFLAGS := -std=c++17 -O2 -g -Wall -Wextra -Wpedantic -Werror -pthread
LDFLAGS := -pthread
export PYTHONDONTWRITEBYTECODE := 1
ifeq ($(SANITIZE),1)
CXXFLAGS := -std=c++17 -O1 -g -Wall -Wextra -Wpedantic -Werror -pthread -fsanitize=address,undefined -fno-omit-frame-pointer -fno-pie
LDFLAGS += -fsanitize=address,undefined -no-pie
endif
CORE := src/common.cpp src/fs/fs.cpp src/image/image.cpp src/image/codecs.cpp src/scheduler.cpp
APP := $(CORE) src/worker/worker.cpp src/server/server.cpp src/main.cpp
HEADERS := $(wildcard include/*.h) third_party/stb_image.h
.PHONY: all contracts test timing-test improvement-test acceptance-test strict-storage-test clean chaos-test benchmarks sanitizer-test
all: build/oslab
build:
	mkdir -p build
contracts: | build
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -fsyntax-only tests/contracts.cpp
build/oslab: $(APP) $(HEADERS) | build
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(APP) $(LDFLAGS) -o $@
build/unit: $(CORE) tests/unit.cpp $(HEADERS) | build
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) $(CORE) tests/unit.cpp $(LDFLAGS) -o $@
build/ipc_bench: src/common.cpp src/image/image.cpp src/image/codecs.cpp src/scheduler.cpp tests/ipc_bench.cpp $(HEADERS) | build
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) src/common.cpp src/image/image.cpp src/image/codecs.cpp src/scheduler.cpp tests/ipc_bench.cpp $(LDFLAGS) -o $@
build/cache_bench: src/common.cpp src/fs/fs.cpp tests/cache_bench.cpp $(HEADERS) | build
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) src/common.cpp src/fs/fs.cpp tests/cache_bench.cpp $(LDFLAGS) -o $@
build/fs_audit: src/common.cpp src/fs/fs.cpp tests/fs_audit.cpp $(HEADERS) | build
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) src/common.cpp src/fs/fs.cpp tests/fs_audit.cpp $(LDFLAGS) -o $@
build/fs_audit-asan: src/common.cpp src/fs/fs.cpp tests/fs_audit.cpp $(HEADERS) | build
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -O1 -fsanitize=address,undefined -fno-omit-frame-pointer -fno-pie src/common.cpp src/fs/fs.cpp tests/fs_audit.cpp $(LDFLAGS) -fsanitize=address,undefined -no-pie -o $@
build/fs_faults.so: tests/fs_faults.c | build
	$(CC) -shared -fPIC -Wall -Wextra -Werror tests/fs_faults.c -ldl -o $@
build/timing_image: src/common.cpp src/fs/fs.cpp tests/timing_image.cpp $(HEADERS) | build
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) src/common.cpp src/fs/fs.cpp tests/timing_image.cpp $(LDFLAGS) -o $@
build/time_clock.so: tests/time_clock.c | build
	$(CC) -shared -fPIC -Wall -Wextra -Werror tests/time_clock.c -ldl -o $@
build/service_fault.so: tests/service_fault.c | build
	$(CC) -shared -fPIC -Wall -Wextra -Werror $< -o $@
build/fs_lifecycle: src/common.cpp src/fs/fs.cpp tests/fs_lifecycle.cpp $(HEADERS) | build
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) src/common.cpp src/fs/fs.cpp tests/fs_lifecycle.cpp $(LDFLAGS) -o $@
improvement-test: all build/fs_lifecycle build/service_fault.so
	python3 -B tests/improvements.py
build/oslab-asan: $(APP) $(HEADERS) | build
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -O1 -fsanitize=address,undefined -fno-omit-frame-pointer -fno-pie $(APP) $(LDFLAGS) -fsanitize=address,undefined -no-pie -o $@
build/unit-asan: $(CORE) tests/unit.cpp $(HEADERS) | build
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -O1 -fsanitize=address,undefined -fno-omit-frame-pointer -fno-pie $(CORE) tests/unit.cpp $(LDFLAGS) -fsanitize=address,undefined -no-pie -o $@
test: all build/unit
	python3 tests/run.py
timing-test: all build/timing_image build/time_clock.so
	python3 -B tests/timing_regressions.py
strict-storage-test: all build/unit build/fs_audit build/fs_faults.so
	python3 -B tests/fs_gate.py
	python3 -B tests/strict_storage.py
acceptance-test: test timing-test strict-storage-test improvement-test
	python3 tests/patch_regressions.py
	python3 tests/run.py --chaos --skip-unit --seed 20261207
	python3 tests/run.py --chaos --skip-unit --seed 20261208
	python3 tests/run.py --chaos --skip-unit --seed 42
chaos-test: all build/unit
	python3 tests/run.py --chaos
benchmarks: all build/ipc_bench build/cache_bench
	python3 tests/benchmarks.py
	python3 tests/ipc_metrics.py
sanitizer-test: build/oslab-asan build/unit-asan build/fs_audit-asan build/fs_faults.so build/timing_image build/time_clock.so build/fs_lifecycle build/service_fault.so
	OSLAB_BIN=$(CURDIR)/build/oslab-asan OSLAB_FS_AUDIT=$(CURDIR)/build/fs_audit-asan python3 -B tests/strict_storage.py --probe-only
	OSLAB_BIN=$(CURDIR)/build/oslab-asan OSLAB_UNIT=$(CURDIR)/build/unit-asan python3 tests/run.py
	OSLAB_BIN=$(CURDIR)/build/oslab-asan python3 -B tests/timing_regressions.py
	OSLAB_BIN=$(CURDIR)/build/oslab-asan python3 -B tests/improvements.py
	OSLAB_BIN=$(CURDIR)/build/oslab-asan python3 tests/patch_regressions.py --skip-performance
	OSLAB_BIN=$(CURDIR)/build/oslab-asan python3 tests/run.py --chaos --skip-unit
clean:
	rm -f build/oslab build/unit build/oslab-asan build/unit-asan build/ipc_bench build/cache_bench build/fs_audit build/fs_audit-asan build/fs_faults.so build/timing_image build/time_clock.so build/fs_lifecycle build/service_fault.so
