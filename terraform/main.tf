# Hetzner resources for El Taller: the Storage Box that holds the offsite
# backup (backup/ and the `backup` service in compose.yaml).
#
#   scripts/terraform.sh plan
#   scripts/terraform.sh apply    also writes .secrets/backup/repository
#
# The state is in .secrets/terraform.tfstate, out of git: it holds the box's
# password. If it is lost, import the box again:
#   scripts/terraform.sh import hcloud_storage_box.backup <id>

terraform {
  required_version = ">= 1.9"

  required_providers {
    hcloud = {
      source  = "hetznercloud/hcloud"
      version = "~> 1.60"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  backend "local" {
    path = "../.secrets/terraform.tfstate"
  }
}

# Reads HCLOUD_TOKEN, which scripts/terraform.sh sets from .secrets/hcloud-token.
provider "hcloud" {}

variable "backup_ssh_public_key" {
  description = "Public key the NAS's backup service logs in with. scripts/terraform.sh reads it from .secrets/backup/storagebox_ed25519.pub."
  type        = string
}

variable "storage_box_type" {
  description = "Storage Box plan. bx21 is 5 TB."
  type        = string
  default     = "bx21"
}

variable "location" {
  description = "Hetzner location of the Storage Box."
  type        = string
  default     = "fsn1"
}

# The API requires a password. Backups log in with the ssh key; the password
# is only for emergencies: scripts/terraform.sh output -raw storage_box_password
resource "random_password" "storage_box" {
  length           = 32
  min_upper        = 2
  min_lower        = 2
  min_numeric      = 2
  min_special      = 2
  override_special = "-_!$%=+#"
}

resource "hcloud_storage_box" "backup" {
  name             = "eltaller-backup"
  storage_box_type = var.storage_box_type
  location         = var.location
  password         = random_password.storage_box.result
  ssh_keys         = [trimspace(var.backup_ssh_public_key)]

  # Only ssh (restic uses sftp). zfs_enabled shows the box's snapshots as
  # read-only folders under .zfs/snapshot, so a restore can read from one.
  access_settings = {
    reachable_externally = true
    ssh_enabled          = true
    samba_enabled        = false
    webdav_enabled       = false
    zfs_enabled          = true
  }

  # Daily snapshots, taken by Hetzner and managed only through this API. The
  # NAS's ssh key can't delete them, so a compromised NAS can't wipe the
  # backup's history. Hours are UTC: this is after the nightly backup.
  snapshot_plan = {
    max_snapshots = 14
    hour          = 10
    minute        = 0
  }

  delete_protection = true

  labels = {
    managed-by = "terraform"
    purpose    = "offsite-backup"
  }

  lifecycle {
    # Hetzner can't change a box's ssh keys, so the provider replaces the box,
    # which deletes the backup. Never let Terraform do that: to rotate the
    # key, add the new one on the box over ssh instead (docs/services.md).
    ignore_changes  = [ssh_keys]
    prevent_destroy = true
  }
}

output "restic_repository" {
  description = "restic repository location, for .secrets/backup/repository."
  value       = "sftp:${hcloud_storage_box.backup.username}@${hcloud_storage_box.backup.server}:restic"
}

output "storage_box_server" {
  value = hcloud_storage_box.backup.server
}

output "storage_box_password" {
  value     = random_password.storage_box.result
  sensitive = true
}
