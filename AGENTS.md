# AGENTS.md

## Overview
Docker homelab infrastructure repo using Ansible + docker-compose. Pangolin fronts all web services via Traefik + WireGuard tunnel.

## Repo Structure
- `gateway/` — pangolin, gerbil, traefik (plus `config/`, `docker-compose.yml`, `deploy.sh`)
- `site/` — newt (`docker-compose.yml`, `hosts.yml`)
- `stacks/` — 20+ app stacks, each with `docker-compose.yml` (e.g. mealie, vaultwarden, portainer)
- `ansible/` — playbooks (`deploy-gateway.yml`, `deploy-stacks.yml`, `push-tools.yml`, `setup-host.yml`), roles (`docker_stack`, `site_tools`), inventory (`hosts.yml`, `group_vars/`, `host_vars/`)
- `scripts/` — utility scripts (volume migration, stack/host resolution)
- `notes/` — design docs (deployment plan, orchestrator notes)

## Working with Stacks
Each stack lives under `stacks/<name>/docker-compose.yml`. To validate:
```bash
docker compose -f stacks/<name>/docker-compose.yml config
```
Don't commit `.env` files — they're Ansible-templated.

## Working with Ansible
Run `ansible-playbook --check` for dry-run before committing:
```bash
ansible-playbook ansible/playbooks/deploy-stacks.yml --check
```
Don't touch secrets without explicit approval.

## Guardrails
- Never modify `.env` files directly.
- Always run syntax validation before pushing.
- PR titles should use conventional commits format (`feat:`, `fix:`, `chore:`, etc).

## Testing
- `docker compose -f <stack>/docker-compose.yml config` — validates compose syntax.
- `ansible-playbook --syntax-check <playbook.yml>` — validates playbooks.
