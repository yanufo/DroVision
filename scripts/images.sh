#!/bin/bash
# Docker images for a site laptop. Sourced by bundle.sh and install.sh.
# Keep this list up to date when a pipeline or DAG changes its image.

# The DroVision stack (built by build.sh --release)
APP_IMAGES=(
    drovision-drovision-app
    drovision-mysql
)

# Pipeline images not on Harbor: saved into the bundle
BUNDLED_IMAGES=(
    meiji-solar-preprocess   # SolarPreprocessingPipeline
    webodm/odx:gpu           # started by meiji-solar-preprocess (odx.docker_image in the Solar config.yaml)
)

# Airflow's own images: NOT in the bundle, loaded on the site from
# airflow_images.tar (docs/site-install.md)
AIRFLOW_IMAGES=(
    apache/airflow:2.6.3m
    postgres:13
    redis:latest
)

# Pipeline images on Harbor: NOT in the bundle, pulled by install.sh on the
# site (needs docker login with an authorized account).
HARBOR_IMAGES=(
    harbor.je.gec.local/revida_pipeline/detect-cuda-version          # SolarWorkflowPipeline
    harbor.je.gec.local/dronet_gve/solarbdm-ubuntu-24.04             # SolarWorkflowPipeline
    harbor.je.gec.local/dronet_gve/egatbdmp3-tensorrt-23.04-py3      # EGATWorkflowPipeline
    harbor.je.gec.local/dronet_gve/egatftpupload                     # EGATWorkflowPipeline
    harbor.je.gec.local/dronet_gve/egatworkflowcleanup               # EGATWorkflowPipeline
    harbor.je.gec.local/dronet_gve/egatbdmtrigger                    # starts EGATWorkflowPipeline (/deployment/EGAT/EGAT_BDM_Trigger)
)

# SolarWorkflowPipeline also needs ONE of these, chosen by the site GPU's CUDA
# version (nvidia-smi; set_trt_tag in Airflow's dags/modules/utility.py).
# v1.3.6 is VA_INFERENCE_STACK_VER in dags/modules/module_env.py.
TRT_IMAGE_PREFIX=harbor.je.gec.local/common_modules/va-inference-stack-tensorrt
TRT_IMAGE_VERSION=v1.3.6
TRT_TAGS=(
    "25.06-py3:CUDA 12.9 or newer"
    "24.10-py3:CUDA 12.6 to 12.8"
    "23.04-py3:older CUDA"
)
