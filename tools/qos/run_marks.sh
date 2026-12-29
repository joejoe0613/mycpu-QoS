#!/usr/bin/env bash
# Default Forward pipeline, DMA idle. Build via the existing T5 gates.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
out="$PWD/build/qos/marks"
arch=rv32im_zicsr
mkdir -p "$out"
python3 -B tools/qos/test_marks.py
make -C software BUILD="$PWD/build" ARCH="$arch" PLATFORM=mycpu dhrystone qrcode
sw="$PWD/build/sw/mycpu/$arch"
for policy in base v1; do
    args=(-C 5-soc BUILD="$PWD/build" VARIANT=Forward ARCH="$arch" QOS="$policy"
          TXN_OVERHEAD=0 QOS_LOG=0 RAM_WAIT=0 SYNC_READ=1)
    make "${args[@]}" verilator
    # Ask Make for the selected model, including any student-specific suffix.
    model=$(make -s --no-print-directory "${args[@]}" --eval='qos-model: ; @echo $(OUT)/Vsim' qos-model)
    bash tools/qos/check_marks.sh "$policy" "$model" "$sw" "$out"
done
cmp "$out/base-dhrystone.stdout" "$out/v1-dhrystone.stdout"
cmp "$out/base-dhrystone.marks" "$out/v1-dhrystone.marks"
echo "PASS base/v1 idle DMA Dhrystone counters"
