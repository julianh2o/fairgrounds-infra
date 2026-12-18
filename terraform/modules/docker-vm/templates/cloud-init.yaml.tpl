#cloud-config
hostname: ${hostname}

users:
  - name: user
    sudo: ALL=(ALL) NOPASSWD:ALL
    shell: /bin/bash
    ssh_authorized_keys:
      - ${ssh_public_key}

# Key-only bootstrap. playbooks/setup/vm.yaml removes `user` and disables
# cloud-init once ansible has taken over (cloud_init_lockdown.yaml).
ssh_pwauth: false

runcmd:
  - systemctl restart ssh

power_state:
  mode: reboot
