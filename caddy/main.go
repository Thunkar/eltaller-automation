// Caddy with the plugins that this house needs. `go.mod` pins the versions.
package main

import (
	caddycmd "github.com/caddyserver/caddy/v2/cmd"

	_ "github.com/caddy-dns/ovh"
	_ "github.com/caddyserver/caddy/v2/modules/standard"
	_ "github.com/mholt/caddy-dynamicdns"
)

func main() {
	caddycmd.Main()
}
