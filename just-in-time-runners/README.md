# Just-in-Time GitHub Actions Runners

**Bertrand Mbanwi · Platform engineering · Azure, Terraform, Python and GitHub Actions**

A self-hosted build can leave files, dependencies and credentials behind for the next job. I designed this platform to give one trusted job a fresh VM, then account for every resource until cleanup is confirmed. The pilot admits one reservation at a time.

**Try it locally** with Python 3.11. The demo runs a fixed subprocess and exercises the same webhook, workflow trust and cleanup policies used by the private deployment project. GitHub and Azure observations are synthetic. The Azure storage rehearsal and backend recovery ran live. A complete Azure runner job remains unverified.

## Run it locally

```sh
git clone --depth 1 https://github.com/bertrandmbanwi/bertrandmbanwi.git
cd bertrandmbanwi/just-in-time-runners
python3 demo.py
python3 -m unittest discover -s tests/unit
```

No account, cloud resources or Python packages are required on macOS or Linux. The [demo](demo.py) rejects two unsafe requests, starts a clean workspace for one accepted job, verifies the output and removes the workspace. The clock advances in code to test the deadlines. A temporary directory provides no security isolation. The demo accepts no user-supplied commands.

| Observation | Decision | Operational consequence |
|---|---|---|
| Signed body changed or source repository differs | Block admission | No workspace starts |
| Job just finished | WAIT | Allow two minutes for log finalization |
| Grace period elapsed | DESTROY | Request cleanup through Terraform |
| Azure empty, GitHub unknown | VERIFY_GITHUB_REMOVAL | Keep the reservation open |
| Both empty, evidence stale | INVESTIGATE | Require a new observation |
| Both empty, evidence fresh | MARK_DELETED | Retain a terminal record |
| Boot timeout, ownership unknown | INVESTIGATE | Refuse deletion until ownership is proven |

## How the Azure design works

```mermaid
flowchart TD
    A["GitHub workflow job"] --> B["Webhook Function · verify signature"]
    B --> C["Azure Storage Queue"]
    C --> D["Worker · verify run and reserve capacity"]
    D <--> E["Table Storage · leases and spending"]
    D --> F["Hosted Terraform workflow"]
    F -->|Provision| G["Disposable Ubuntu VM"]
    G -->|Managed identity| D
    D -->|One-time configuration| G
    G -->|One job over HTTPS| A
    H["Independent recovery workflow"] -->|Check both inventories| E
    H -->|Request cleanup| F
    F -->|Destroy VM and networking| G
```

1. **Authenticate twice.** The [webhook parser](controllers/jit_runner/webhook.py) checks the raw body. A valid signature alone cannot authorize compute. The [trust policy](controllers/jit_runner/trust.py) compares fresh job and run records against an approved actor, workflow, repository, commit, branch and runner class.
2. **Reserve before provisioning.** The private controller tracks outstanding spend and capacity. The [cost module](infra/modules/session-cost) adds 50% contingency to a complete estimate and blocks new sessions at 80% of monthly exposure. Cloud billing can arrive late, so cleanup does not release a spending hold.
3. **Separate execution from infrastructure.** Hosted workflows manage Terraform independently of the disposable guest. Each reservation has a separate state key. The [VM module](infra/modules/runner) attaches network rules before boot, disables password login and enables Secure Boot and vTPM. A public IP supports outbound traffic. TCP 443 egress is broader than a GitHub-only allowlist.
4. **Bind delivery to the VM.** The [guest authorization checks](controllers/jit_runner/guest_auth.py) tie the request to the expected identity. The [guest launcher](guest/start_runner.py) enforces a one-shot start and a maximum 45-minute lease. The package manifest is an offline test pin with live use disabled.
5. **Verify cleanup independently.** The [recovery policy](controllers/jit_runner/recovery.py) treats an unknown inventory as unresolved. GitHub deregistration alone says nothing about the VM, disk, NIC or IP. A separate hosted workflow can request Terraform cleanup even if the guest fails to start.

## When setup expired

In November 2026 the Azure session expired after backend creation and before the platform initialized its ledger. Normal teardown required a signed ledger checkpoint. No checkpoint could exist. Provisioning more infrastructure to manufacture one would have violated the expired lease.

I implemented a separate recovery path. It checked for an empty workload group, inspected state versions and leases, and limited the reviewed destruction plan to the ten owned backend resources. After Terraform ran, independent Azure inventory checks confirmed all ten were absent. The bootstrap state was empty and unlocked.

**What went wrong** was the teardown deadline. Backend storage survived for roughly 105 minutes past expiry. The recovery procedure now covers this partially initialized state. The original spending reservation remained in place pending billing reconciliation. The cleanup result covers the backend only. Separate access and identity cleanup is still unverified.

## Reproduce the cost checks

With Terraform 1.16.4, run the provider-free suite from this directory.

```sh
terraform -chdir=infra/modules/session-cost init -backend=false
terraform -chdir=infra/modules/session-cost test
```

The [19 test cases](infra/modules/session-cost/tests/cost.tftest.hcl) use synthetic prices. Try changing the estimate or expiry in a local copy to see which precondition fails. The [runner module tests](infra/modules/runner/tests/runner.tftest.hcl) use a mock Azure provider and require the pinned provider plugin.

## Evidence and limits

| Scope | Result |
|---|---|
| Public edition | 74 Python unit tests and 19 Terraform cost tests passed. The local rehearsal checks its own decisions and exits on mismatch. |
| Private deployment project | 254 pipeline tests passed locally, including Terraform state contention and recovery. Hosted CI previously passed the Azure provider mock and Azurite suites. |
| Live infrastructure | Azure storage locking, recovery and backend teardown verified. |
| Still unmeasured | Live VM startup, job latency, end-to-end cleanup time, repeatability and final cloud charges. |

This public edition includes the policies, guest code, Terraform modules and tests. Deployment workflows, cloud configuration, state and operational logs stay private. The tradeoff is startup time. A fresh VM and a reviewed Terraform pipeline add latency, so I would measure queue-to-start time before expanding the pool.

[GitHub runner security guidance](https://docs.github.com/en/actions/reference/security/secure-use) · [GitHub webhook verification](https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries) · [Terraform tests](https://developer.hashicorp.com/terraform/language/tests)
