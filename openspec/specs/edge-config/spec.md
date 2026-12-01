# edge-config Specification

## Purpose

Keeps the reverse proxy honest: what it serves is derived from the declared routes,
a hostname change is a declaration change, and a rendered configuration is proven
equal to what the target serves before it replaces it.

## Requirements

### Requirement: The proxy serves exactly the declared routes

The reverse proxy configuration SHALL be generated from the inventory's routes for
that target. A hostname that is not declared MUST NOT be served, and a declared
hostname MUST be served by the upstream it names.

#### Scenario: A declared route
- **WHEN** the configuration is rendered for a target
- **THEN** every hostname the inventory declares for it appears once, pointing at
  the declared upstream

#### Scenario: An undeclared hostname
- **WHEN** the proxy receives a request for a hostname no route declares
- **THEN** no site block answers it

### Requirement: One site per deployment and upstream

Hostnames that name the same deployment and the same upstream SHALL share one site
block, so that a site with several names holds one certificate rather than one per
name.

#### Scenario: Three names, one site
- **WHEN** three declared hostnames name the same deployment and upstream
- **THEN** one site block carries all three and one certificate covers them

#### Scenario: One deployment, two upstreams
- **WHEN** a deployment is reachable through two different upstreams
- **THEN** it is two site blocks, because the behaviour differs

### Requirement: A rendered configuration is proven before it is applied

A rendered configuration SHALL be proven equal to what the target serves before it
replaces the live file. Equality is compared on the parsed configuration, not on
text, so that comments, host order and an `import` split do not count as
differences.

#### Scenario: Render equals live
- **WHEN** the rendered and live files are parsed and compared
- **THEN** the apply proceeds

#### Scenario: Render is narrower
- **WHEN** the parsed live configuration carries a handler the render does not
- **THEN** the apply is refused and the missing behaviour is named

### Requirement: Behaviour the declaration cannot express is a refusal

Where a served site carries behaviour the inventory has no word for, the proxy
configuration MUST NOT be applied from a render that omits it, and the omission
SHALL be named rather than accepted. A directive whose value is a credential MUST
NOT be declared in the repository.

#### Scenario: Site with a password
- **WHEN** a served site requires authentication whose secret cannot be declared
- **THEN** the render is refused for that target until the site is retired or the
  secret is supplied outside the repository

#### Scenario: Site with an SPA fallback
- **WHEN** a served site rewrites missing paths to an index file and the
  declaration cannot express it
- **THEN** the refusal names the fallback as the reason, not "routes differ"

### Requirement: The proxy's admin endpoint stays on loopback

The proxy's administrative endpoint SHALL listen on a loopback address only, so
that no change to the target's addresses makes it reachable from outside.

#### Scenario: Admin endpoint
- **WHEN** the configuration is rendered for any target
- **THEN** the administrative endpoint is bound to `127.0.0.1`

### Requirement: A path allowlist is enforced or rejected

A path handle that declares `allow_from` SHALL gate every request handled by that
path. If the proxy cannot enforce the allowlist for the declared upstream,
validation MUST reject the route rather than render an ungated handler.

#### Scenario: Allowed and denied clients use a gated upstream
- **WHEN** a path with `allow_from` is rendered for an upstream that supports the gate
- **THEN** an allowed source reaches the upstream and every other source receives a denial

#### Scenario: File upstream cannot enforce the gate
- **WHEN** a path declares both `allow_from` and a file upstream that the renderer cannot gate
- **THEN** validation rejects the route and no Caddy configuration is applied

### Requirement: A route may declare paths, and the proxy serves exactly those

A route whose upstream is a set of paths SHALL be rendered as path handles inside
the site block for its hostname. A path the declaration does not name MUST NOT be
proxied, and a path handle MUST name an upstream and a method policy where the
path accepts a write — so that a private service becomes reachable at one path
without publishing its hostname or its UI.

#### Scenario: Declared path handles
- **WHEN** a route declares two path handles for a hostname
- **THEN** the rendered site block proxies exactly those two paths and serves
  nothing else on that hostname

#### Scenario: An undeclared path
- **WHEN** a request arrives at the host on a path no route declares
- **THEN** no handler answers it and the proxy returns its own error rather than
  reaching the upstream

#### Scenario: A path that accepts a write
- **WHEN** a declared path accepts a `POST`
- **THEN** the declaration names the credential the path requires, and the render
  refuses where that credential cannot be expressed outside the repository

#### Scenario: Paths without an upstream
- **WHEN** a route declares a path handle with no upstream
- **THEN** validation refuses the declaration instead of rendering a dead path
