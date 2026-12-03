# AGENTS.md

## Overview

Docker homelab infrastructure repo using Ansible and docker-compose. Pangolin fronts all web services via Traefik and a WireGuard tunnel.

## Repo structure

- `gateway/` - pangolin, gerbil, traefik (plus `config/`, `docker-compose.yml`, `deploy.sh`)
- `site/` - newt (`docker-compose.yml`, `hosts.yml`)
- `stacks/` - app stacks, each with `docker-compose.yml` (for example mealie, vaultwarden, portainer)
- `ansible/` - playbooks (`deploy-gateway.yml`, `deploy-stacks.yml`, `push-tools.yml`, `setup-host.yml`), roles (`docker_stack`, `site_tools`), inventory (`hosts.yml`, `group_vars/`, `host_vars/`)
- `scripts/` - utility scripts (volume migration, stack and host resolution). `scripts/vikunja/` is retired; Homelab tracking lives in Linear.
- `notes/` - design docs (deployment plan, orchestrator notes)

## Git and pull requests

Homelab work tracks to a Linear issue on the Homelab team (key `HL`).

- Branch from `main`: `cterrile/HL-73-short-kebab-slug`
- PR title: `[HL-73] Short title`
- PR body includes `Fixes HL-73` and a link to the Linear issue
- Commit, push, and open a PR only when asked

## Working with stacks

Each stack lives under `stacks/<name>/docker-compose.yml`. Validate with:

```bash
docker compose -f stacks/<name>/docker-compose.yml config
```

Stack `.env` files are rendered at deploy time. Ansible reads secret values from the environment (supplied by Infisical) and writes them with `ansible/roles/docker_stack/templates/env.j2`. The gateway `.env` is rendered in `ansible/playbooks/deploy-gateway.yml`. Do not commit `.env` files and do not edit them on the host. Change which keys are rendered in the template or the stack's `secrets` list. Change secret values in Infisical.

## Working with Ansible

Validate a playbook locally before committing:

```bash
ansible-playbook --syntax-check ansible/playbooks/deploy-stacks.yml
```

`ansible-playbook --check` is a deploy dry-run. It needs inventory, SSH, and secrets, so run it only when someone asks for a dry-run.

Do not touch secrets without explicit approval.

## Guardrails

- Never modify rendered `.env` files directly.
- Run syntax validation before pushing.
- Do not use `scripts/vikunja/`.

## Testing

- `docker compose -f stacks/<name>/docker-compose.yml config` validates compose syntax.
- `ansible-playbook --syntax-check ansible/playbooks/<playbook>.yml` validates a playbook.
