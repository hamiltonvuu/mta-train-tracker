package gateways

import (
	"fmt"
	"io"
	"net/http"
	"sync"
	"time"

	"mta-train-tracker/go/internal/transit"
)

const MTAURL = "https://api-endpoint.mta.info/Dataservice/mtagtfsfeeds/nyct%2F"

// MTA is the real feeds, over HTTP.
type MTA struct {
	baseURL string
	client  *http.Client // one client, so connections are reused between refreshes
}

func NewMTA(baseURL string) *MTA {
	// One HTTP/1.1 connection per feed, as in Python. A shared HTTP/2 one was slower.
	// Built from scratch: a clone of http.DefaultTransport still offers HTTP/2 during the
	// TLS handshake, and the MTA then answers in a protocol this client won't read.
	transport := &http.Transport{
		Proxy:               http.ProxyFromEnvironment,
		Protocols:           new(http.Protocols),
		MaxIdleConnsPerHost: len(transit.Feeds),
		IdleConnTimeout:     90 * time.Second,
	}
	transport.Protocols.SetHTTP1(true)
	return &MTA{baseURL, &http.Client{Transport: transport, Timeout: 10 * time.Second}}
}

// Fetch gets every feed in parallel. Results are in the same order as transit.Feeds.
func (m *MTA) Fetch() []transit.FeedResult {
	results := make([]transit.FeedResult, len(transit.Feeds))
	var wg sync.WaitGroup
	for i, f := range transit.Feeds {
		wg.Go(func() { results[i] = m.fetch(f) })
	}
	wg.Wait()
	return results
}

func (m *MTA) fetch(f transit.Feed) transit.FeedResult {
	start := time.Now()
	data, err := m.download(m.baseURL + f.Path)
	result := transit.FeedResult{Feed: f, Bytes: len(data), Fetch: time.Since(start), Err: err}
	if err != nil {
		return result
	}
	fetched := time.Now()
	result.Trips, result.Err = decode(data, 0)
	result.Parse = time.Since(fetched)
	return result
}

func (m *MTA) download(url string) ([]byte, error) {
	response, err := m.client.Get(url) // asks for gzip and decompresses by itself
	if err != nil {
		return nil, err
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("status %s", response.Status)
	}
	return io.ReadAll(response.Body)
}
