#!/bin/bash
# Example usage scripts for process-raw-ont
# Author: Thomas X. Garcia, PhD, HCLD

# ==============================================================================
# BASIC USAGE EXAMPLES
# ==============================================================================

# 1. Simple processing (no transfers)
python3 process-raw-ont.py /data/MinION_run_001

# 2. Process with BAM transfer only
python3 process-raw-ont.py /data/MinION_run_002 \
    --transfer-bam /mnt/analysis/bam_files

# 3. Process with both BAM and raw data transfer
python3 process-raw-ont.py /data/MinION_run_003 \
    --transfer-bam /mnt/analysis/bam_files \
    --transfer-raw /mnt/backup/raw_sequencing

# ==============================================================================
# CLINICAL PRODUCTION EXAMPLES
# ==============================================================================

# 4. Clinical sample with strict quality filters
python3 process-raw-ont.py /data/patient_WGS_001 \
    --transfer-bam /mnt/clinical/validated_bams \
    --transfer-raw /mnt/hipaa_compliant/raw_backup \
    --seqkit-m 1500 \
    --seqkit-Q 15 \
    --threads 24 \
    --log-level INFO \
    --log-file /var/log/ont_processing/patient_WGS_001.log

# 5. High-priority clinical sample with maximum resources
python3 process-raw-ont.py /data/urgent_clinical_sample \
    --transfer-bam /mnt/clinical/stat_analysis \
    --threads 48 \
    --max-file-handles 200 \
    --max-futures 2000 \
    --seqkit-m 2000 \
    --seqkit-Q 20 \
    --log-level DEBUG

# ==============================================================================
# RESEARCH LABORATORY EXAMPLES
# ==============================================================================

# 6. Large PromethION run with high concurrency
python3 process-raw-ont.py /data/promethion_48hour_run \
    --threads 64 \
    --max-file-handles 300 \
    --max-futures 3000 \
    --transfer-bam /mnt/research/project_X/bams \
    --transfer-raw /mnt/archive/promethion_runs \
    --log-level INFO

# 7. Active sequencing run (no compression to save resources)
python3 process-raw-ont.py /data/active_minion_run \
    --keep-decompressed \
    --transfer-bam /mnt/realtime_analysis/bams \
    --threads 8 \
    --log-level WARNING

# ==============================================================================
# BATCH PROCESSING EXAMPLES
# ==============================================================================

# 8. Process multiple samples in sequence
for sample in /data/batch_run_*/; do
    echo "Processing: $sample"
    python3 process-raw-ont.py "$sample" \
        --transfer-bam /mnt/batch_analysis/bams \
        --transfer-raw /mnt/batch_archive/raw \
        --threads 24 \
        --log-file "/var/log/ont/$(basename $sample).log"
done

# 9. Parallel processing of multiple samples (using GNU parallel)
find /data -maxdepth 1 -name "ONT_run_*" -type d | \
parallel -j 3 python3 process-raw-ont.py {} \
    --transfer-bam /mnt/parallel_output/bams \
    --threads 8 \
    --log-level INFO

# ==============================================================================
# QUALITY CONTROL EXAMPLES
# ==============================================================================

# 10. Stringent QC for variant calling
python3 process-raw-ont.py /data/variant_calling_sample \
    --seqkit-m 5000 \
    --seqkit-Q 25 \
    --transfer-bam /mnt/high_quality/bams \
    --threads 32 \
    --log-level DEBUG \
    --log-file /var/log/qc/high_stringency.log

# 11. Relaxed QC for metagenomic analysis
python3 process-raw-ont.py /data/metagenome_sample \
    --seqkit-m 500 \
    --seqkit-Q 10 \
    --transfer-bam /mnt/metagenomics/bams \
    --threads 24

# ==============================================================================
# TROUBLESHOOTING EXAMPLES
# ==============================================================================

# 12. Debug mode with maximum logging
python3 process-raw-ont.py /data/problematic_run \
    --log-level DEBUG \
    --log-file /tmp/debug_run.log \
    --threads 4 \
    --max-file-handles 50

# 13. Recovery from interrupted run (idempotent)
python3 process-raw-ont.py /data/interrupted_run \
    --transfer-bam /mnt/recovery/bams \
    --transfer-raw /mnt/recovery/raw \
    --threads 16 \
    --log-level INFO

# ==============================================================================
# SYSTEM INTEGRATION EXAMPLES
# ==============================================================================

# 14. Integration with downstream analysis pipeline
python3 process-raw-ont.py /data/new_sample && \
    python3 /opt/pipelines/variant_caller.py \
        --input /data/MERGED_fastq/MERGED_new_sample_Q20_1kb.bam \
        --output /data/variants/new_sample.vcf

# 15. Scheduled processing via cron
# Add to crontab: 0 2 * * * /opt/scripts/nightly_ont_processing.sh
# nightly_ont_processing.sh content:
#!/bin/bash
# for run_dir in /data/ont_staging/*/; do
#     if [ -f "$run_dir/sequencing_complete.flag" ]; then
#         python3 /opt/process-raw-ont/process-raw-ont.py "$run_dir" \
#             --transfer-bam /mnt/nightly/bams \
#             --transfer-raw /mnt/archive/$(date +%Y%m%d) \
#             --threads 32
#         mv "$run_dir" /data/ont_processed/
#     fi
# done

# ==============================================================================
# CONTAINERIZED DEPLOYMENT
# ==============================================================================

# 16. Docker execution
docker run -v /data:/data -v /mnt:/mnt process-raw-ont:latest \
    python3 /app/process-raw-ont.py /data/container_run \
    --transfer-bam /mnt/docker_output/bams \
    --threads 24

# 17. Kubernetes job
# kubectl apply -f process-ont-job.yaml
# See kubernetes/ directory for yaml examples

# ==============================================================================
# MONITORING AND ALERTING
# ==============================================================================

# 18. Process with alerting on failure
python3 process-raw-ont.py /data/critical_sample \
    --transfer-bam /mnt/critical/bams \
    --transfer-raw /mnt/critical/backup \
    --threads 32 \
    --log-file /var/log/critical_sample.log || \
    mail -s "ONT Processing Failed: critical_sample" lab@example.com < /var/log/critical_sample.log

# 19. Process with metrics collection
/usr/bin/time -v python3 process-raw-ont.py /data/benchmark_run \
    --threads 24 2>&1 | tee /var/log/metrics/benchmark_run.txt