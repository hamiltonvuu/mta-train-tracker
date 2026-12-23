package transit

import "time"

// Stop is one station a train will call at.
type Stop struct {
	StopID string
	ETA    int64 // Unix seconds; 0 if the feed gave no time
}

// Trip is one train. Stops are in the order it will make them.
// This is all the core knows about a feed: nothing about protobuf or the MTA's servers.
type Trip struct {
	Route string
	Stops []Stop
}

// FeedResult is what one feed gave. Trips is meaningless if Err is set.
type FeedResult struct {
	Feed  Feed
	Trips []Trip
	Bytes int
	Fetch time.Duration
	Parse time.Duration
	Err   error
}
