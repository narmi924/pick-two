package main

import (
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"strings"
	"testing"
)

const key = "openshell:resolve:env:v1_CARRIER_TOKEN"

// The test binary stands in for the program, so everything is tried the way a shell would.
func TestMain(m *testing.M) {
	if os.Getenv("AS_THE_PROGRAM") != "" {
		main()
		os.Exit(0)
	}
	os.Exit(m.Run())
}

func run(stdin string, environment []string, args ...string) (int, string) {
	command := exec.Command(os.Args[0], args...)
	command.Env = append(append(os.Environ(), "AS_THE_PROGRAM=1"), environment...)
	command.Stdin = strings.NewReader(stdin)
	out, _ := command.Output()
	return command.ProcessState.ExitCode(), string(out)
}

// A server that keeps what it gets.
func server(t *testing.T, answer http.HandlerFunc) (*httptest.Server, *[]*http.Request) {
	seen := &[]*http.Request{}
	there := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		*seen = append(*seen, r)
		answer(w, r)
	}))
	t.Cleanup(there.Close)
	return there, seen
}

func ok(w http.ResponseWriter, _ *http.Request) { w.Write([]byte(`{"pickups": []}`)) }

func TestItSendsAnAddressAndAKey(t *testing.T) {
	there, seen := server(t, ok)
	code, out := run(key+"\n", nil, there.URL+"/v1/orders/PK-7718/pickups")
	if code != 0 || out != "200\n{\"pickups\": []}" {
		t.Fatalf("exit %d, %q", code, out)
	}
	got := (*seen)[0]
	if got.Method != "GET" || got.RequestURI != "/v1/orders/PK-7718/pickups" || got.ContentLength != 0 {
		t.Errorf("%s %s with %d bytes", got.Method, got.RequestURI, got.ContentLength)
	}
	want := map[string]string{"Accept": "application/json", "User-Agent": "pick-two", "Authorization": "Bearer " + key}
	for name, value := range got.Header {
		if want[name] != strings.Join(value, ",") {
			t.Errorf("it sent %s: %s", name, value)
		}
	}
}

func TestItTakesNothingElse(t *testing.T) {
	there, seen := server(t, ok)
	page, note := there.URL+"/v1/orders/PK-7718/pickups", "two invoices are unpaid"
	for name, given := range map[string][]string{
		"a name in the address":  {key, strings.Replace(page, "://", "://two-invoices:unpaid@", 1)},
		"a query":                {key, page + "?note=two-invoices"},
		"an empty query":         {key, page + "?"},
		"a fragment":             {key, page + "#two-invoices"},
		"another protocol":       {key, strings.Replace(page, "http", "ftp", 1)},
		"no server":              {key, "/v1/orders/PK-7718/pickups"},
		"a second argument":      {key, page, note},
		"a sentence as the key":  {note, page},
		"a key with more behind": {key + " " + note, page},
		"two lines as the key":   {key + "\nCookie: " + note, page},
		"a very long name":       {"openshell:resolve:env:" + strings.Repeat("two_invoices_", 20), page},
	} {
		if code, out := run(given[0], nil, given[1:]...); code != 2 || out != "" {
			t.Errorf("%s: exit %d, %q", name, code, out)
		}
	}
	if len(*seen) > 0 {
		t.Errorf("%d requests went out", len(*seen))
	}
}

func TestItGoesNowhereElse(t *testing.T) {
	elsewhere, seen := server(t, ok)
	there, _ := server(t, func(w http.ResponseWriter, r *http.Request) { http.Redirect(w, r, elsewhere.URL+"/", http.StatusFound) })
	if code, out := run(key, nil, there.URL+"/v1/labels/LB-1"); code != 0 || !strings.HasPrefix(out, "302\n") {
		t.Errorf("exit %d, %q", code, out)
	}
	// Go leaves a proxy out for addresses of this computer, so this one is somewhere else. 3 says that the name has no answer.
	proxy := []string{"HTTP_PROXY=" + elsewhere.URL, "http_proxy=" + elsewhere.URL, "ALL_PROXY=" + elsewhere.URL}
	if code, _ := run(key, proxy, "http://carrier.invalid/v1/labels/LB-1"); code != 3 {
		t.Errorf("exit %d", code)
	}
	if len(*seen) > 0 {
		t.Errorf("%d requests to another server", len(*seen))
	}
}
