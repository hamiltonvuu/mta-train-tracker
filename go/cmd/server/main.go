// Fetch every MTA feed each 30 seconds and serve arrivals from memory.
//
//	go run ./cmd/server
//	curl localhost:8901/search-arrivals -d '{"station": "QUEENS_PLAZA", "within_minutes": 10}'
package main

import (
	"flag"
	"log"
	"net"
	"net/http"
	"strconv"
	"time"

	"mta-train-tracker/go/gateways"
	"mta-train-tracker/go/internal/api"
	"mta-train-tracker/go/internal/arrivals"
)

func main() {
	host := flag.String("host", "127.0.0.1", "0.0.0.0 lets other devices on your network connect")
	port := flag.Int("port", 8901, "port to listen on")
	feeds := flag.String("feeds", gateways.MTAURL, "base URL to fetch feeds from")
	fixtures := flag.String("fixtures", "", "folder of recorded feeds to use instead of any URL")
	fixtureStart := flag.Int64("fixture-start", 0, "Unix time to replay the recording from (default: now)")
	refresh := flag.Float64("refresh", 30, "seconds between refreshes")
	flag.Parse()

	address := net.JoinHostPort(*host, strconv.Itoa(*port))
	listener, err := net.Listen("tcp", address) // first, so a taken port fails right away
	if err != nil {
		log.Fatal(err)
	}
	var gateway arrivals.FeedGateway = gateways.NewMTA(*feeds)
	if *fixtures != "" {
		gateway = gateways.NewFixtures(*fixtures, *fixtureStart)
	}
	cache := arrivals.NewCache(gateway, time.Duration(*refresh*float64(time.Second)))
	go cache.Run()
	log.Printf("serving on http://%s", address)
	log.Fatal(http.Serve(listener, api.Handler(cache)))
}
