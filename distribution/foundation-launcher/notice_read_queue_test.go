package main

import "testing"

func TestNoticeReadQueueSkipsRepeatedClickWhileReading(t *testing.T) {
	var q noticeReadQueue
	if !q.selectKey("a", false) || q.selectKey("a", false) || q.start() != "a" ||
		q.selectKey("a", false) || q.start() != "" || !q.finish("a") {
		t.Fatal("one click or a burst should perform exactly one read")
	}
	if !q.selectKey("a", false) || q.start() != "a" || !q.finish("a") {
		t.Fatal("a later click must be able to retry or refresh")
	}
}

func TestNoticeReadQueueReusesActiveReadWhenSelectedAgain(t *testing.T) {
	var q noticeReadQueue
	q.selectKey("a", false)
	q.start()
	q.selectKey("b", false)
	q.selectKey("a", false)
	if !q.finish("a") || q.start() != "" {
		t.Fatal("show the selected active read instead of reading it twice")
	}
}

func TestNoticeReadQueueOnlyShowsNewestDifferentClick(t *testing.T) {
	var q noticeReadQueue
	q.selectKey("a", false)
	q.start()
	q.selectKey("b", false)
	q.selectKey("c", false)
	if q.finish("a") || q.start() != "c" || !q.finish("c") {
		t.Fatal("discard a superseded view and skip intermediate queued reads")
	}
}

func TestNoticeReadQueueShowsCheckingWhenReopeningWithoutRepeatingRead(t *testing.T) {
	var q noticeReadQueue
	if !q.selectKey("a", true) || q.start() != "a" {
		t.Fatal("opening must show checking and start the first read")
	}
	if !q.selectKey("a", true) || q.start() != "" {
		t.Fatal("a new window must show checking while reusing the current read")
	}
	if q.selectKey("a", false) || !q.finish("a") {
		t.Fatal("an already open window must coalesce a duplicate and show the result")
	}
	if !q.selectKey("a", true) || q.start() != "a" {
		t.Fatal("a later open after completion must allow a fresh read")
	}
}
