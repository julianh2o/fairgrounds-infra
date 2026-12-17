module "ceto" {
  source = "./modules/docker-vm"

  hostname    = "ceto"
  description = "Docker Services VM"
  node_name   = var.proxmox_node_name
  vm_id       = 100
  machine     = "q35"
  bios        = "ovmf"

  # Resources
  cpu_cores    = 4
  memory_mb    = 7168
  disk_size_gb = 200

  network_bridge = "vmbr0"
  ip_address     = "10.10.0.10/24"

  # RTX 2070 SUPER, all 4 functions, via the PVE mapping made by
  # playbooks/setup/gpu_passthrough.yaml. Passing a device through pins all of
  # ceto's RAM on njord (no swap/KSM/balloon): that's what the 7 GB budget is for.
  cpu_type = "host"
  hostpci_devices = [{
    device  = "hostpci0"
    mapping = "gpu-nvidia"
    pcie    = true
    rombar  = true
    xvga    = false # compute only (Immich ML / CUDA), the VM keeps its virtual display
  }]
}

output "ceto_vm_id" {
  value       = module.ceto.vm_id
}

output "ceto_vm_name" {
  value       = module.ceto.vm_name
}
