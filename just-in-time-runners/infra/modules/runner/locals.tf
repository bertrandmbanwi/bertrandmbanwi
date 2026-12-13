locals {
  # Stable per reservation, short enough for Azure/Linux resource names.
  name = "jit-${substr(sha256("${var.reservation.session_id}/${var.reservation.reservation_id}"), 0, 20)}"
  tags = merge(var.reservation, {
    project    = "just-in-time-runners"
    managed_by = "terraform"
    component  = "runner"
  })
}

locals {
  # Repository source copied into the reviewed private Terraform workspace.
  # These files contain no credentials; the VM requests its own bearer token.
  guest_files = ["install_runner.py", "start_runner.py", "fetch_configuration.py", "runner-package.json", "bootstrap.sh"]
  guest_config = var.guest_delivery == null ? null : {
    users = ["default", {
      name        = "jitrunner"
      system      = true
      lock_passwd = true
      shell       = "/usr/sbin/nologin"
      homedir     = "/var/lib/jit-runner"
      sudo        = null
    }]
    apt = {
      preserve_sources_list = false
      primary               = [{ arches = ["default"], uri = "https://archive.ubuntu.com/ubuntu" }]
      security              = [{ arches = ["default"], uri = "https://security.ubuntu.com/ubuntu" }]
    }
    write_files = concat([for name in local.guest_files : {
      path        = "/opt/jit/${name}"
      owner       = "root:root"
      permissions = "0444"
      encoding    = "b64"
      content     = filebase64("${path.module}/../../../guest/${name}")
      }], [{
      path        = "/etc/systemd/system/jit-runner.service"
      owner       = "root:root"
      permissions = "0444"
      content     = <<-UNIT
        [Unit]
        Description=Single-use GitHub JIT runner
        After=network-online.target cloud-final.service
        Wants=network-online.target
        ConditionPathExists=!/var/lib/jit-runner/runner/.jit-started
        [Service]
        Type=exec
        User=jitrunner
        Group=jitrunner
        WorkingDirectory=/var/lib/jit-runner/runner
        ExecStart=/usr/bin/python3 /opt/jit/fetch_configuration.py --host ${var.guest_delivery.host} --client-id ${var.guest_delivery.client_id} --session ${var.reservation.session_id} --reservation ${var.reservation.reservation_id} --runner-directory /var/lib/jit-runner/runner --reserved-at ${var.reservation.reserved_at} --expires-at ${var.reservation.expires_at}
        Environment=PYTHONDONTWRITEBYTECODE=1
        Restart=no
        RuntimeMaxSec=45min
        TimeoutStopSec=10
        KillMode=control-group
        SendSIGKILL=yes
        UMask=0077
        LimitCORE=0
        NoNewPrivileges=true
        CapabilityBoundingSet=
        ProtectSystem=strict
        ProtectHome=true
        PrivateTmp=true
        RestrictSUIDSGID=true
        ReadWritePaths=/var/lib/jit-runner
        StandardOutput=null
        StandardError=journal
      UNIT
    }])
    runcmd = [["timeout", "--kill-after=10s", "480s", "/bin/bash", "/opt/jit/bootstrap.sh"]]
  }
  guest_custom_data = local.guest_config == null ? null : base64encode("#cloud-config\n${jsonencode(local.guest_config)}")
}
