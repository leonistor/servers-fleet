# static-deployment Specification

## Purpose
A deployment whose shape is `static` is installed from a built artifact into the
document root its own route declares, and is proven served — so that a static site
is deployed from the repository rather than by copying files onto a target.

## Requirements

### Requirement: A static deployment's document root comes from its route

The install SHALL determine its destination from the `file` upstream of the route
that names the deployment, on the target it runs against. A deploy MUST NOT carry
its own copy of the document root, and MUST stop with the reason when no such route
is declared.

#### Scenario: Route declared
- **WHEN** the deploy runs on a target whose declaration gives the deployment a
  `file` upstream
- **THEN** the built site is installed at exactly that path

#### Scenario: No route declared
- **WHEN** the deploy runs where the declaration gives the deployment no `file`
  upstream
- **THEN** it stops and names the missing declaration instead of choosing a path

### Requirement: A static install is idempotent and refuses a missing artifact

The install SHALL copy the built artifact so that a second run with an unchanged
artifact changes nothing on the target, and SHALL refuse to run at all when the
local artifact is absent or incomplete rather than deploy an empty document root.

#### Scenario: Second run, same artifact
- **WHEN** the deploy runs twice with an unchanged build
- **THEN** the second run reports no changes and does not restart the proxy

#### Scenario: Artifact missing
- **WHEN** the local build directory is absent or holds no `index.html`
- **THEN** the deploy stops before touching the target

### Requirement: A static site is proven served

Landing a static deployment SHALL be verified by an HTTPS request that returns the
served document, and the target's observation SHALL list the declared hostname. A
running proxy is not evidence on its own.

#### Scenario: Verification
- **WHEN** the deploy has completed and Caddy has the rendered route
- **THEN** an HTTPS request to the declared hostname returns the site, the
  observation records that hostname as served, and drift reports nothing

#### Scenario: Route rendered, nothing served
- **WHEN** the proxy holds the route but the document root is empty
- **THEN** the request fails and the deployment is not called landed
