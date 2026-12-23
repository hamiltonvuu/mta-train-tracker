// Package gateways connects to outside services. Only this folder knows their formats
// and addresses; everything it returns is in the core's own types.
package gateways

import (
	"cmp"
	"fmt"

	"google.golang.org/protobuf/proto"

	"mta-train-tracker/go/gateways/gtfsrt"
	"mta-train-tracker/go/internal/transit"
)

// decode translates the GTFS-realtime protobuf format into trips. rebase, if not zero,
// shifts the times so that the feed's own timestamp becomes rebase.
func decode(data []byte, rebase int64) ([]transit.Trip, error) {
	message := &gtfsrt.FeedMessage{}
	if err := proto.Unmarshal(data, message); err != nil {
		return nil, fmt.Errorf("decode: %w", err)
	}
	var offset int64
	if rebase != 0 {
		offset = rebase - int64(message.GetHeader().GetTimestamp())
	}
	var trips []transit.Trip
	for _, entity := range message.GetEntity() {
		update := entity.GetTripUpdate() // nil for other entities; its getters still work
		if len(update.GetStopTimeUpdate()) == 0 {
			continue
		}
		trip := transit.Trip{Route: update.GetTrip().GetRouteId()}
		for _, s := range update.GetStopTimeUpdate() {
			eta := cmp.Or(s.GetArrival().GetTime(), s.GetDeparture().GetTime())
			if eta != 0 {
				eta += offset
			}
			trip.Stops = append(trip.Stops, transit.Stop{StopID: s.GetStopId(), ETA: eta})
		}
		trips = append(trips, trip)
	}
	return trips, nil
}
