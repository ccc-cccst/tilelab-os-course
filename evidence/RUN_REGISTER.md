# Run ownership and temporary resources

Node: CCC, local Ubuntu under WSL2, user c. No remote nodes participate.
Unit checks started 2026-12-07; registration recorded during the first validation run.
Owned temporary directory: `code/tmp/unit-stage1`, containing test images and backups.
Persistent evidence: `code/evidence/unit-stage1.log`, source, build configuration and tests.
No shared datasets, model weights or external shared storage are used.
No named `/dev/shm` assets are used; future SHM workers use anonymous memfd mappings.
Other files under `/tmp` and `/dev/shm` are outside this experiment's cleanup scope.
Initial unit fixtures were cleaned after their results persisted and dependency checks
passed: see `cleanup-initial-unit.json`. Later runs register and clean through the test
runner; cleanup records include node, paths, disk bytes and memory policy.
Final node/resource audit: `final-audit.json`.
