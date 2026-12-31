# Azure VM deployment

This template provisions an Ubuntu VM, a **static Standard IPv4 public IP**,
and a network security group. The VM installs Docker and Docker Compose. The
static IP is intended to be registered with Angel One as the broker-visible
client IP.

This creates billable Azure resources. Student credits may cover some usage,
but do not make the VM, public IP, disk, or network transfer free. Check the
Azure pricing estimate and your subscription's regional VM availability
before deploying. `Standard_B2s` is the default starting size; change `vmSize`
only after checking that the chosen size can run the web stack and live worker.
No Azure resources are created by this repository automatically.

## Provision

Use an SSH key and restrict SSH to your current public IPv4. Do not enable
password login or open SSH to `0.0.0.0/0`.

```powershell
az login
az account show
az group create --name rg-autonomous-trading --location centralindia

ssh-keygen -t ed25519 -f "$HOME\.ssh\azure-trading"
$sshPublicKey = Get-Content "$HOME\.ssh\azure-trading.pub" -Raw
$sshSourceAddress = (Invoke-RestMethod https://api.ipify.org).Trim()

az deployment group what-if `
  --resource-group rg-autonomous-trading `
  --template-file deploy/azure/main.bicep `
  --parameters adminUsername=azureuser `
               sshPublicKey="$sshPublicKey" `
               sshSourceAddress="$sshSourceAddress"
```

Review the `what-if` output and subscription charges before creating resources:

```powershell
az deployment group create `
  --name trading-vm `
  --resource-group rg-autonomous-trading `
  --template-file deploy/azure/main.bicep `
  --parameters adminUsername=azureuser `
               sshPublicKey="$sshPublicKey" `
               sshSourceAddress="$sshSourceAddress"

$publicIp = az deployment group show `
  --name trading-vm `
  --resource-group rg-autonomous-trading `
  --query properties.outputs.publicIpAddress.value `
  --output tsv
Write-Output $publicIp
```

Register the returned public IP with Angel One only after confirming the
account's SmartAPI requirements. The template attaches this static public IP
to the VM network interface so outbound traffic uses the registered address.
If you change or replace the VM or IP resource, verify the egress address
again. The private IP is also statically assigned as `10.42.1.4`; use it for
`ANGELONE_CLIENT_LOCAL_IP` if required by your SmartAPI configuration.

## Install and run the application

Add a DNS `A` record for a domain you control pointing to `$publicIp`. Copy the
repository revision containing this deployment and live-worker code to the VM
using your normal private-repository access method. Do not place GitHub tokens,
SSH private keys, or broker credentials in Bicep parameters or cloud-init.

Connect using the private key generated above:

```powershell
ssh -i "$HOME\.ssh\azure-trading" azureuser@$publicIp
```

On the VM, set up the checked-out repository:

```bash
cd /opt/autonomous-ai-trading
cp .env.example .env
chmod 600 .env
nano .env
```

Set `APP_DOMAIN` to the DNS name and keep all live-order flags false. Start the
web app with HTTPS:

```bash
sudo docker compose --profile cloud up --build -d
```

Verify the IP from the VM before registering it with Angel One:

```bash
curl --fail https://api.ipify.org
```

Persistent database and live state use Docker's `trading-data` volume on the
VM's OS disk. Back it up before upgrades and do not delete the VM or disk
without backing up the volume. Azure deallocation reduces VM compute charges,
but storage and the static IP may continue to incur charges.

## Live-trading boundary

Provisioning Azure does **not** arm or validate live trading. Do not set the
live flags or start the `live` Compose profile until the broker confirms the
required order and stop-order contract, the strategy passes a meaningful
out-of-sample evaluation, and you have separately verified account identity,
IP registration, and recovery procedures. The supplied strategy remains
disabled. Do not copy broker credentials into this repository or send them in
chat.
