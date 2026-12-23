package arrivals

import (
	"errors"
	"testing"
	"time"

	"mta-train-tracker/go/internal/transit"
)

// fakeGateway satisfies FeedGateway just by having a Fetch method.
type fakeGateway struct{ results []transit.FeedResult }

func (f *fakeGateway) Fetch() []transit.FeedResult { return f.results }

func TestAFailingFeedKeepsItsLastTrains(t *testing.T) {
	feed := transit.Feeds[0]
	train := trip("7", stop{"718N", 60}, stop{"701N", 900})
	gateway := &fakeGateway{[]transit.FeedResult{{Feed: feed, Trips: []transit.Trip{train}}}}
	cache := NewCache(gateway, time.Second)

	cache.Refresh()
	gateway.results = []transit.FeedResult{{Feed: feed, Err: errors.New("boom")}}
	cache.Refresh()

	stats := cache.Current().Stats
	if stats.FeedsOK != 0 || stats.Arrivals != 1 {
		t.Errorf("got %d feeds ok and %d arrivals, want 0 and 1", stats.FeedsOK, stats.Arrivals)
	}
}
