// declared-read gets one address for the records room and sends nothing else.
//
// OpenShell lets no other program in that room talk to the records and the systems. The agent in there has a shell and
// can run this too, so it takes the address as its only argument and, on standard input, OpenShell's placeholder for the
// key. There is no way to hand it a header, a cookie, a body or another method.
package main

import (
	"crypto/tls"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"strings"
	"time"
)

// OpenShell puts the key in the place of this, and refuses a name that it doesn't know.
var placeholder = regexp.MustCompile(`^openshell:resolve:env:[A-Za-z_][A-Za-z0-9_]{0,79}$`)

// A list in one of the systems has a few hundred lines at most.
const largest = 8 << 20

func main() {
	if len(os.Args) != 2 {
		stop(2, "Give me one address.")
	}
	// A name before the @ would go out as a header, and a query is a place to write in.
	to, err := url.Parse(os.Args[1])
	if err != nil || to.Host == "" || (to.Scheme != "http" && to.Scheme != "https") || to.User != nil || to.RawQuery != "" || to.ForceQuery || to.Fragment != "" {
		stop(2, "I take a plain address, without a name, a query or a fragment.")
	}
	request, err := http.NewRequest(http.MethodGet, to.String(), nil)
	if err != nil {
		stop(2, "I take a plain address.")
	}
	request.Header = http.Header{"Accept": {"application/json"}, "User-Agent": {"pick-two"}}
	said, _ := io.ReadAll(io.LimitReader(os.Stdin, 200))
	if key := strings.TrimSpace(string(said)); key != "" {
		if !placeholder.MatchString(key) {
			stop(2, "That is not one of OpenShell's placeholders.")
		}
		request.Header.Set("Authorization", "Bearer "+key)
	}
	client := http.Client{
		Timeout: 40 * time.Second,
		// No proxy from the environment, no second protocol, and no address that a server sends us on to.
		Transport:     &http.Transport{Proxy: nil, TLSNextProto: map[string]func(string, *tls.Conn) http.RoundTripper{}, DisableCompression: true},
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
	reply, err := client.Do(request)
	if err != nil {
		var name *net.DNSError
		if errors.As(err, &name) {
			// Nothing was sent, so whoever called may simply ask again.
			stop(3, "The name of the server has no answer.")
		}
		stop(1, "No answer: "+errors.Unwrap(err).Error())
	}
	defer reply.Body.Close()
	fmt.Println(reply.StatusCode)
	if _, err := io.Copy(os.Stdout, io.LimitReader(reply.Body, largest)); err != nil {
		stop(1, "The answer broke off.")
	}
}

func stop(code int, why string) {
	fmt.Fprintln(os.Stderr, why)
	os.Exit(code)
}
