package arrivals_test

import (
	"testing"

	"mta-train-tracker/go/gateways"
	"mta-train-tracker/go/internal/arrivals"
	"mta-train-tracker/go/internal/transit"
)

// go test ./internal/arrivals -bench . -benchmem

func BenchmarkDecode(b *testing.B) {
	gateway := gateways.NewFixtures("../../../../tests/fixtures", 0)
	for b.Loop() {
		gateway.Fetch()
	}
}

func BenchmarkIndex(b *testing.B) {
	var trips []transit.Trip
	for _, r := range gateways.NewFixtures("../../../../tests/fixtures", 0).Fetch() {
		trips = append(trips, r.Trips...)
	}
	for b.Loop() {
		arrivals.Build(trips)
	}
}
