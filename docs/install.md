# Installing DroVision on a site laptop

Setup needs internet, and access to the company GitLab and Harbor (network or
VPN). Afterwards everything runs offline.

This folder holds the DroVision and Solar preprocessing images, their settings
and the Solar DAG. It goes in `/deployment/drovision`. Airflow, the other DAGs and
the models live beside it in `/deployment` and come from their own repositories.

## Before you start (new laptop only)

You need Ubuntu (on Windows: WSL2) with:

- the NVIDIA driver (on Windows: installed in Windows, not in WSL)
- [Docker Engine](https://docs.docker.com/engine/install/ubuntu/) (not Docker Desktop), with your user in the `docker` group
- the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html), including its "Configuring Docker" step
- an SSH server for the Right-of-Way upload: `sudo apt install -y openssh-server && sudo systemctl enable --now ssh`
- Harbor's certificate in `/etc/docker/certs.d/harbor.je.gec.local/ca.crt` (same path on the build machine)

WSL2 only: put this in `/etc/wsl.conf`, then run `wsl --shutdown` in PowerShell.
It starts Docker with WSL and allows Airflow's shared `/data` mount.

```
[boot]
systemd=true
command=mount --make-rshared /
```

## Install

**1. Create `/deployment/drovision`** (on WSL: inside Ubuntu, not under `/mnt`):

```bash
sudo mkdir -p /deployment/drovision
sudo chown $USER: /deployment /deployment/drovision
```

Copy the contents of this folder into it, then load the images:

```bash
cd /deployment/drovision
docker load -i images.tar
docker pull @ODX_IMAGE@
docker tag @ODX_IMAGE@ webodm/odx:gpu
```

**2. Create the data folders:**

```bash
sudo mkdir -p /data/solar /data/EGAT/inspections/{row,pylon,pylon_database,solar} /data/EGAT/inspections/output/row
sudo chown -R $USER: /data/solar /data/EGAT
```

DroVision only uses `row`. The other EGAT folders stay empty, but the EGAT trigger
watches them, so they must exist.

**3. Set up the rest of `/deployment`** from its repositories, then check the list in
[What /deployment must contain](#what-deployment-must-contain).

**4. Pull the images the DAGs use.** Do this here: Airflow cannot use your
Harbor login, and offline nothing can be pulled.

```bash
docker login harbor.je.gec.local
H=harbor.je.gec.local
for image in \
    revida_pipeline/detect-cuda-version \
    common_modules/va-inference-stack-tensorrt-25.06-py3:v1.3.6 \
    dronet_gve/solarbdm-ubuntu-24.04 \
    dronet_gve/egatbdmp3-tensorrt-23.04-py3 \
    dronet_gve/egatftpupload \
    dronet_gve/egatworkflowcleanup \
    dronet_gve/egatbdmtrigger
do docker pull $H/$image || echo "FAILED: $image"; done
```

`25.06-py3` is for CUDA 12.9 or newer (see `nvidia-smi`). Use `24.10-py3` for
12.6 to 12.8, and `23.04-py3` for older versions.

**5. Add the Solar DAG**, with this laptop's values in its three settings:

```bash
sed -e "s|^REPO_DIR = .*|REPO_DIR = \"/deployment/drovision/solar\"|" \
    -e "s|^RUN_AS = .*|RUN_AS = \"$(id -u):$(id -g)\"|" \
    -e "s|^DOCKER_GID = .*|DOCKER_GID = \"$(stat -c %g /var/run/docker.sock)\"|" \
    /deployment/drovision/solar/SolarPreprocessingPipeline.py \
    > /deployment/solar/airflow/Airflow/dags/dronet/solar/SolarPreprocessingPipeline.py
```

**6. Start everything.** Airflow first, because DroVision joins its network:

```bash
cd /deployment/solar/airflow/Airflow && docker compose up -d --build
cd /deployment/EGAT/EGAT_BDM_Trigger && docker compose up -d
cd /deployment/drovision && docker compose up -d
```

**7. Enable the DAGs.** In Airflow (<http://localhost:8082>, login `airflow` /
`airflow`), switch on `SolarPreprocessingPipeline`, `SolarWorkflowPipeline` and
`EGATWorkflowPipeline`.

**8. Test.** In DroVision (<http://localhost:8501>), submit one Solar and one
Right-of-Way report. Both must reach `Completed`. Then disconnect the network
and submit one of each again.

**9. Desktop shortcut (Windows only).** In Ubuntu:

```bash
mkdir -p /mnt/c/DroVision
cp /deployment/drovision/windows_launcher/* /mnt/c/DroVision/
cd /mnt/c/DroVision && wscript.exe Create_Shortcut.js
```

This puts a DroVision shortcut on the Desktop and in the Start menu. It shows a
loading window until DroVision is ready (up to 3 minutes after Windows starts), then
opens it. Any Windows folder works instead of `C:\DroVision`; if you move it, run
`Create_Shortcut.js` there again. Settings and details: `README.txt` in that folder.

## What /deployment must contain

When this was written (December 2026), a fresh clone was **not** enough: these
were only on the build machine. Copy them from there if they are still missing.

| Path under `/deployment` | Why |
|---|---|
| `solar/models/` | Solar models; not in git |
| `EGAT/EGAT_BDM_P3/Config/EGAT_Row_Detector/` | Right-of-Way model; ignored by git |
| `EGAT/EGAT_BDM_P3/Config/InspectRow.xml` | Must name `best_ckpt_0_FP16.json`; the committed file names another model |
| `solar/airflow/Airflow/dags/dronet/EGAT/EGATWorkflowPipeline.py` | Must use `harbor.je.gec.local` images and `/deployment/EGAT/...` mounts |
| `solar/airflow/Airflow/dags/modules/report.py` | Must use `solarbdm-ubuntu-24.04` |
| `EGAT/EGAT_FTP_Upload/Config/config.json` | `SFTP` `user` and `password`: an account on this laptop that can write to `/data/EGAT/inspections/output/row` |

Clone `solar/airflow` with `--recurse-submodules`. Use that Airflow only: do not
run `EGAT/Run.sh`, which starts a different one.

The `.engine` model files work only on the GPU type they were built for. If
detection fails on another GPU, they must be rebuilt.

## Updating

Back up the database, and keep the laptop's own `config/.env`: MySQL keeps the
passwords of its first start.

```bash
docker exec drovision-mysql sh -c 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysqldump -u root drovision_db' > ~/backup.sql
```

Copy the new files over `/deployment/drovision`, **except `config/.env`** (and any settings
changed on the laptop). Then load the images, as in step 1, repeat step 5, and run
`docker compose up -d`. On Windows, also copy `windows_launcher/*` to the shortcut's
folder again (step 9).

## If something fails

| Problem | Do this |
|---|---|
| `network airflow_default ... not found` | Start Airflow first (step 6) |
| DroVision does not open | `cd /deployment/drovision && docker compose ps`, then `docker compose logs --tail 50` |
| A report stays `Queued` | Is its DAG switched on (step 7)? Right-of-Way: `docker logs egatbdmtrigger` |
| A task cannot find or pull an image | Pull it (step 4) |
| `EGATFTPUpload` fails | Check the SFTP account and `systemctl status ssh` |
| The Windows shortcut says DroVision could not start | It names what it waited for; details in `%LOCALAPPDATA%\DroVision\launcher.log`. If Ubuntu is not WSL's default distribution (`wsl -l -v`), set `$wslDistro` in `Start_DroVision.ps1` |
