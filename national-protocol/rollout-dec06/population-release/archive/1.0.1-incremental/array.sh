#!/usr/bin/env bash
#SBATCH --cpus-per-task=1
#SBATCH --ntasks=1
set -euo pipefail
: "${SCIENCE_PYTHON:?Set to the pinned Explorer Python executable}"
export PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
action=$1
shift
if [[ $action == worker ]]; then
    exec "$SCIENCE_PYTHON" -B "$PROTOCOL_DIR/campaign.py" worker "$@" --chain "$SLURM_ARRAY_TASK_ID"
fi
"$SCIENCE_PYTHON" -B "$PROTOCOL_DIR/campaign.py" audit "$@"
exec "$SCIENCE_PYTHON" -B "$PROTOCOL_DIR/continue_slurm.py" "$@"
