FROM python:3.12.16-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
WORKDIR /opt/peak
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY statewide_only.py vote_reconciliation.py gate_checks.py campaign.py protocol.py tree_candidate.py perimeters.py mac_sweep.py slurm_plan.py continue_slurm.py test_protocol.py replay_check.py ./
COPY protocol.json release.json array.sh ./
COPY states/ states/
ENV PYTHONHASHSEED=0 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
CMD ["sh", "-ec", "python -B -m unittest test_protocol && python -B replay_check.py /tmp/replay.json && cat /tmp/replay.json"]
