# kvasir: what starts at boot/login (Windows side)

kvasir is Julian's Windows desktop. It **logs Julian in automatically after boot**, and everything below hangs off that login. None of it can be set from Ansible: `ansible@kvasir` is a WSL user and has no Administrator PowerShell. So these steps are one-time and done by hand, and this file records them.

| What | How it starts | Notes |
|---|---|---|
| WSL (Ubuntu): sshd, strata, NAS mounts | Scheduled Task **`WSL sshd`**, **At log on (Julian)**, logon type **Interactive**, highest privileges, runs `wsl.exe -d Ubuntu --exec /bin/true` | `vmIdleTimeout=-1` in `C:\Users\Julian\.wslconfig` keeps the VM up after `/bin/true` exits. systemd inside starts sshd/strata. |
| NAS shares in WSL | `/etc/fstab` CIFS automounts from `playbooks/services/deploy_kvasir_nas_mounts.yaml` | They don't depend on Windows' mapped drives. `/mnt/{m,p,s}` are symlinks to `/mnt/{Media,Photos,Store}`. |
| Docker Desktop (hindsight container) | Docker Desktop's own "Start Docker Desktop when you sign in" (`settings-store.json` `AutoStart: true`) | The hindsight container has `restart: unless-stopped`, so it comes back as soon as the engine is up. |
| ComfyUI | Scheduled Task `ComfyUI Service` (see `deploy_comfyui.yaml`) | |
| Ollama | Startup-folder shortcut `Ollama.lnk` | |

## Why `WSL sshd` must not be an S4U / "At startup" task
An S4U task ("run whether user is logged on or not") starts WSL in a session with no desktop and no network credentials. Inside WSL that breaks two things:
- running Windows programs: `cmd.exe` / `powershell.exe` fail with `Invalid argument`. That takes down the ComfyUI playbook's `schtasks /run` and any PowerShell check.
- drvfs mounts of mapped drives: `special device S: does not exist`.

Don't keep an "At startup" trigger next to the logon one either. The boot-time start wins the race and WSL ends up in the S4U session again.

## One-time setup (Administrator PowerShell on kvasir)
```powershell
$t = Get-ScheduledTask -TaskName 'WSL sshd'
$trigger   = New-ScheduledTaskTrigger -AtLogOn -User 'Julian'
$principal = New-ScheduledTaskPrincipal -UserId 'Julian' -LogonType Interactive -RunLevel Highest
Set-ScheduledTask -TaskName 'WSL sshd' -Trigger $trigger -Principal $principal -Action $t.Actions -Settings $t.Settings
Get-ScheduledTask -TaskName 'WSL sshd' | Select-Object -ExpandProperty Principal | Format-List UserId,LogonType,RunLevel
(Get-ScheduledTask -TaskName 'WSL sshd').Triggers | Format-List CimClass,UserId,Enabled
```
Expected output: `LogonType : Interactive`, `RunLevel : Highest`, and a single `MSFT_TaskLogonTrigger`. The change takes effect at the next login, so reboot to test.

## Health check after a reboot (from arethusa)
- `ssh -F ssh.config ansible@10.10.0.40 /mnt/c/Windows/System32/cmd.exe /c ver` prints the Windows version (running Windows programs from WSL works)
- `ssh julian@10.10.0.40 'findmnt -t cifs; ls /mnt/s | head -3'`: three CIFS mounts, Store folders listed
- strata `http://10.10.0.40:8080/health` → `loaded: true`; Ollama `:11434/api/tags`; ComfyUI `/system_stats`; hindsight container `Up`
