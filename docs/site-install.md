# Installing DroVision on a site laptop

Do the parts in order. Part B is only for a new laptop.
Replace `<disk>` with the path of the hard disk.

## A. On the build machine: fill the hard disk

In the `drovision` folder:

```bash
./scripts/bundle.sh
cp -r deploy_bundle <disk>/
tar -cf <disk>/deployment.tar -C /deployment \
    --exclude='solar/airflow/Airflow/logs' --exclude='__pycache__' --exclude='.git' \
    solar/airflow solar/models \
    EGAT/EGAT_BDM_P3 EGAT/EGAT_FTP_Upload EGAT/EGAT_BDM_Trigger
source scripts/images.sh
docker save "${AIRFLOW_IMAGES[@]}" -o <disk>/airflow_images.tar
cp /etc/docker/certs.d/harbor.je.gec.local/ca.crt <disk>/
```

The hard disk must now hold:

- [ ] `deploy_bundle/`: DroVision, the Solar configuration and their images
- [ ] `deployment.tar` (about 8 GB): Airflow, the DAGs, the models and the Right-of-Way settings
- [ ] `airflow_images.tar`: the Airflow, Postgres and Redis images
- [ ] `ca.crt`: the certificate for Harbor. Harbor signs with its own certificate,
      so without this file `docker login` and `docker pull` fail. Not needed if you
      use [No access to Harbor](#no-access-to-harbor).

If `docker save` reports that an Airflow image is missing, get them first.
`apache/airflow:2.6.3m` is our own build and is not on Docker Hub:

```bash
docker compose -f /deployment/solar/airflow/Airflow/docker-compose.yml build airflow-webserver
docker pull postgres:13
docker pull redis:latest
```

Format the disk as exFAT or NTFS (FAT32 cannot hold files over 4 GB).
`deployment.tar` contains the SFTP password, so keep the disk safe.

## B. New laptop only: prepare Windows and WSL

The laptop needs an NVIDIA GPU and at least 100 GB of free disk space.

1. Install the NVIDIA driver **in Windows**, not in WSL.
2. In an administrator PowerShell, run this, then restart Windows:
   ```powershell
   wsl --install -d Ubuntu
   ```
3. In Ubuntu, let Docker start with WSL:
   ```bash
   printf '[boot]\nsystemd=true\ncommand=mount --make-rshared /\n' | sudo tee /etc/wsl.conf
   ```
   Run `wsl --shutdown` in PowerShell, then open Ubuntu again.
4. Install **Docker Engine inside Ubuntu** (not Docker Desktop), with the `apt`
   steps at <https://docs.docker.com/engine/install/ubuntu/>.
5. Install the **NVIDIA Container Toolkit** in Ubuntu, with the `apt` steps at
   <https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html>.
6. Connect them, and install the SFTP server for the Right-of-Way upload:
   ```bash
   sudo nvidia-ctk runtime configure --runtime=docker
   sudo systemctl restart docker
   sudo usermod -aG docker $USER
   sudo apt install -y openssh-server
   sudo systemctl enable --now ssh
   ```
   Close the terminal and open it again.

## C. On the laptop: install

Steps 3 and 4 need the **company network or VPN**, because Harbor is not on the
internet. Do them before the laptop goes to a site without it. In the Ubuntu terminal:

**1. Find the hard disk.** Drive `D:` in Windows is `/mnt/d` here. If it is not there:
```bash
sudo mkdir -p /mnt/d && sudo mount -t drvfs D: /mnt/d
```

**2. Copy everything from it:**
```bash
sudo mkdir -p /deployment && sudo chown $USER: /deployment
tar -xf <disk>/deployment.tar -C /deployment
docker load -i <disk>/airflow_images.tar
cp -r <disk>/deploy_bundle ~/drovision
sudo mkdir -p /etc/docker/certs.d/harbor.je.gec.local
sudo cp <disk>/ca.crt /etc/docker/certs.d/harbor.je.gec.local/
```

**3. Log in to Harbor:**
```bash
docker login harbor.je.gec.local
```

**4. Install:**
```bash
cd ~/drovision
bash scripts/install.sh
```
It checks that nothing is missing, pulls the Harbor images, creates the
passwords, and starts Airflow, the Right-of-Way trigger and DroVision. If it
stops, do what it says and run it again.

**5. Set the SFTP account.** In `/deployment/EGAT/EGAT_FTP_Upload/Config/config.json`,
set `user` and `password` under `SFTP` to an account on this laptop that can
write to `/data/EGAT/inspections/output/row`, for example your Ubuntu account.

**6. Test.** Open <http://localhost:8501> in the Windows browser and submit:
- [ ] one Solar report
- [ ] one Right-of-Way report

Both must reach `Completed`. Progress of each step: <http://localhost:8082>
(Airflow; login `airflow` / `airflow` unless it was changed).

## Updating an installed laptop

Copy the new bundle to a new folder, keep the old passwords, and install:

```bash
docker exec drovision-mysql sh -c 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysqldump -u root drovision_db' > ~/backup.sql
mv ~/drovision ~/drovision_old
cp -r <disk>/deploy_bundle ~/drovision
cp ~/drovision_old/config/.env ~/drovision/config/
cd ~/drovision && bash scripts/install.sh
```

If `config/config.yml` or `docker-compose.yml` was edited on the laptop, make
the same edits in the new folder before the last line. Extract
`deployment.tar` again only if the DAGs or models changed: it overwrites
the SFTP account from step 5.

## If something fails

| Problem | Do this |
|---|---|
| `install.sh` stops | Follow its message, then run it again |
| Right-of-Way report stays `Queued` | `docker logs egatbdmtrigger` |
| `EGATFTPUpload` fails in Airflow | Check the SFTP account (step 5) and `systemctl status ssh` |
| `EGATBatchModule` or `InferPanels` fails | Often a different GPU type: the models' `.engine` files must be rebuilt for it |
| Nothing runs after a Windows restart | Open the Ubuntu terminal: WSL and the containers start with it |

### No access to Harbor

On the build machine, in the `drovision` folder, save the Harbor images to the
hard disk (about 31 GB; this includes the TensorRT image for CUDA 12.9 or newer):

```bash
source scripts/images.sh
docker save "${HARBOR_IMAGES[@]}" "$TRT_IMAGE_PREFIX-25.06-py3:$TRT_IMAGE_VERSION" -o <disk>/harbor_images.tar
```

On the laptop, run `docker load -i <disk>/harbor_images.tar` instead of step 3,
and skip the two `ca.crt` lines in step 2.
