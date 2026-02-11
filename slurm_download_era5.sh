#!/bin/bash
#SBATCH --job-name=era5_download
#SBATCH --output=logs/era5_download_%j.out
#SBATCH --error=logs/era5_download_%j.err
#SBATCH --time=12:00:00
#SBATCH --cpus-per-task=8
#SBATCH --mem=16G
#SBATCH --partition=compute

# ============================================================================
# ERA5 Download Job Script for SLURM HPC Systems
# ============================================================================
#
# Usage:
#   sbatch slurm_download_era5.sh [config_file]
#
# Example:
#   sbatch slurm_download_era5.sh config_wrf.yaml
#
# This script:
#   1. Sets up the environment
#   2. Loads required modules
#   3. Runs the parallel ERA5 downloader
#   4. Reports completion status
#
# ============================================================================

# Get start time
START_TIME=$(date +%s)

echo "============================================================================"
echo "ERA5 Download Job Started"
echo "============================================================================"
echo "Job ID: $SLURM_JOB_ID"
echo "Node: $SLURM_NODELIST"
echo "CPUs: $SLURM_CPUS_PER_TASK"
echo "Start time: $(date)"
echo "============================================================================"

# ----------------------------------------------------------------------------
# Environment Setup
# ----------------------------------------------------------------------------

# Load modules (adjust for your HPC system)
# Example for conda-based systems:
module load python/3.10
# module load anaconda3

# Or activate conda environment
# source activate era5_env

# For pip-based installations:
# module load python/3.10
# source /path/to/venv/bin/activate

# Set Python unbuffered output (see output in real-time)
export PYTHONUNBUFFERED=1

# Set working directory
WORK_DIR="/DATA/datasets/era5"
cd $WORK_DIR || exit 1

echo "Working directory: $(pwd)"

# ----------------------------------------------------------------------------
# Configuration
# ----------------------------------------------------------------------------

# Get config file from command line or use default
CONFIG_FILE="${1:-config_wrf.yaml}"

if [ ! -f "$CONFIG_FILE" ]; then
    echo "ERROR: Configuration file not found: $CONFIG_FILE"
    exit 1
fi

echo "Configuration file: $CONFIG_FILE"

# Set number of workers to match allocated CPUs
# Adjust the factor if needed (0.5 = half the CPUs, 1.0 = all CPUs)
NUM_WORKERS=$((SLURM_CPUS_PER_TASK / 2))
if [ $NUM_WORKERS -lt 2 ]; then
    NUM_WORKERS=2
fi

echo "Number of parallel workers: $NUM_WORKERS"

# ----------------------------------------------------------------------------
# Run Download
# ----------------------------------------------------------------------------

echo "============================================================================"
echo "Starting ERA5 download..."
echo "============================================================================"

# Run the downloader
python era5_downloader.py \
    -c "$CONFIG_FILE" \
    --log-level INFO

# Capture exit status
EXIT_STATUS=$?

# ----------------------------------------------------------------------------
# Completion Report
# ----------------------------------------------------------------------------

END_TIME=$(date +%s)
ELAPSED=$((END_TIME - START_TIME))
HOURS=$((ELAPSED / 3600))
MINUTES=$(((ELAPSED % 3600) / 60))
SECONDS=$((ELAPSED % 60))

echo "============================================================================"
echo "ERA5 Download Job Completed"
echo "============================================================================"
echo "End time: $(date)"
echo "Duration: ${HOURS}h ${MINUTES}m ${SECONDS}s"
echo "Exit status: $EXIT_STATUS"

if [ $EXIT_STATUS -eq 0 ]; then
    echo "Status: SUCCESS"
    
    # Optional: Display download statistics
    echo ""
    echo "Download Statistics:"
    echo "--------------------"
    echo "Pressure level files: $(ls -1 pressure_levels/*.grib 2>/dev/null | wc -l)"
    echo "Single level files: $(ls -1 single_levels/*.grib 2>/dev/null | wc -l)"
    echo ""
    echo "Disk usage:"
    du -sh pressure_levels/ single_levels/ 2>/dev/null
    
else
    echo "Status: FAILED"
    echo "Check error log: logs/era5_download_${SLURM_JOB_ID}.err"
    echo "Check download log in: logs/"
fi

echo "============================================================================"

exit $EXIT_STATUS