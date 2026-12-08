"use strict";

var WORKOUT_DB = "egofit-workout-offline-v1";
var WORKOUT_DB_VERSION = 1;
var WORKOUT_PAGE_CACHE = "egofit-workout-page-v1-user-";
var WORKOUT_STATIC_CACHE = "egofit-workout-static-v1";
var WORKOUT_META_CACHE = "egofit-workout-meta-v1";
var WORKOUT_META_URL = new URL("/__egofit_workout_offline_meta__/active-user", self.location.origin).href;
var WORKOUT_PAGE_PATH = "/accounts/profile/workout-programs/";

self.addEventListener("install", function (event) {
    event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", function (event) {
    event.waitUntil(self.clients.claim());
});

function canonicalPageRequest(requestUrl) {
    var url = new URL(requestUrl);
    return new Request(url.origin + url.pathname, { method: "GET" });
}

function setActiveUser(userId) {
    return caches.open(WORKOUT_META_CACHE).then(function (cache) {
        return cache.put(WORKOUT_META_URL, new Response(String(userId), {
            headers: { "Content-Type": "text/plain; charset=utf-8" }
        }));
    });
}

function getActiveUser() {
    return caches.open(WORKOUT_META_CACHE).then(function (cache) {
        return cache.match(WORKOUT_META_URL);
    }).then(function (response) {
        return response ? response.text() : "";
    });
}

function cacheWorkoutPage(request, response) {
    if (!response || !response.ok) return Promise.resolve(response);
    return response.clone().text().then(function (html) {
        var match = /data-workout-offline-user="(\d+)"/.exec(html);
        if (!match) return response;
        var userId = match[1];
        var headers = new Headers(response.headers);
        headers.delete("content-encoding");
        headers.delete("content-length");
        headers.delete("set-cookie");
        var cachedResponse = new Response(html, {
            status: response.status,
            statusText: response.statusText,
            headers: headers
        });
        return Promise.all([
            setActiveUser(userId),
            caches.open(WORKOUT_PAGE_CACHE + userId).then(function (cache) {
                return cache.put(canonicalPageRequest(request.url), cachedResponse);
            })
        ]).then(function () { return response; });
    }).catch(function () { return response; });
}

function pageFromCache(request) {
    return getActiveUser().then(function (userId) {
        if (!userId) return Response.error();
        return caches.open(WORKOUT_PAGE_CACHE + userId).then(function (cache) {
            return cache.match(canonicalPageRequest(request.url));
        }).then(function (response) { return response || Response.error(); });
    });
}

function cacheStaticAssets(assetUrls) {
    return caches.open(WORKOUT_STATIC_CACHE).then(function (cache) {
        var assets = (assetUrls || []).filter(function (assetUrl) {
            try {
                var url = new URL(assetUrl, self.location.origin);
                return url.origin === self.location.origin && url.pathname.indexOf("/static/") === 0;
            } catch (_error) {
                return false;
            }
        });
        return Promise.all(assets.map(function (assetUrl) {
            var request = new Request(assetUrl, { credentials: "same-origin" });
            return fetch(request).then(function (response) {
                if (response && response.ok) return cache.put(request, response.clone());
            }).catch(function () {});
        }));
    });
}

self.addEventListener("fetch", function (event) {
    var request = event.request;
    if (request.method !== "GET") return;
    var url = new URL(request.url);
    if (request.mode === "navigate" && url.pathname === WORKOUT_PAGE_PATH) {
        event.respondWith(fetch(request).then(function (response) {
            return cacheWorkoutPage(request, response);
        }).catch(function () {
            return pageFromCache(request);
        }));
        return;
    }
    if (url.origin === self.location.origin && url.pathname.indexOf("/static/") === 0) {
        event.respondWith(fetch(request).then(function (response) {
            if (response && response.ok) {
                var copy = response.clone();
                caches.open(WORKOUT_STATIC_CACHE).then(function (cache) { cache.put(request, copy); });
            }
            return response;
        }).catch(function () {
            return caches.open(WORKOUT_STATIC_CACHE).then(function (cache) {
                return cache.match(request).then(function (response) { return response || Response.error(); });
            });
        }));
    }
});

function openWorkoutDatabase() {
    return new Promise(function (resolve, reject) {
        var request = indexedDB.open(WORKOUT_DB, WORKOUT_DB_VERSION);
        request.onupgradeneeded = function () {
            var db = request.result;
            if (!db.objectStoreNames.contains("submissions")) db.createObjectStore("submissions", { keyPath: "id" });
            if (!db.objectStoreNames.contains("meta")) db.createObjectStore("meta", { keyPath: "key" });
        };
        request.onsuccess = function () { resolve(request.result); };
        request.onerror = function () { reject(request.error); };
    });
}

function readWorkoutSubmissions() {
    return openWorkoutDatabase().then(function (db) {
        return new Promise(function (resolve, reject) {
            var request = db.transaction("submissions", "readonly").objectStore("submissions").getAll();
            request.onsuccess = function () { resolve(request.result || []); };
            request.onerror = function () { reject(request.error); };
        });
    });
}

function writeWorkoutSubmission(record) {
    return openWorkoutDatabase().then(function (db) {
        return new Promise(function (resolve, reject) {
            var transaction = db.transaction("submissions", "readwrite");
            transaction.objectStore("submissions").put(record);
            transaction.oncomplete = resolve;
            transaction.onerror = function () { reject(transaction.error); };
            transaction.onabort = function () { reject(transaction.error); };
        });
    });
}

function removeWorkoutSubmission(id) {
    return openWorkoutDatabase().then(function (db) {
        return new Promise(function (resolve, reject) {
            var transaction = db.transaction("submissions", "readwrite");
            transaction.objectStore("submissions").delete(id);
            transaction.oncomplete = resolve;
            transaction.onerror = function () { reject(transaction.error); };
            transaction.onabort = function () { reject(transaction.error); };
        });
    });
}

function sendWorkoutSubmission(record) {
    var body = new URLSearchParams();
    (record.entries || []).forEach(function (entry) { body.append(entry[0], entry[1]); });
    return fetch(record.action, {
        method: "POST",
        body: body,
        credentials: "include",
        headers: { "X-Requested-With": "XMLHttpRequest", "Accept": "application/json" }
    }).then(function (response) {
        var contentType = response.headers.get("content-type") || "";
        if (!contentType.includes("application/json")) {
            record.status = "blocked";
            record.error = "برای ارسال، دوباره وارد حساب خود شوید.";
            return writeWorkoutSubmission(record).then(function () { return false; });
        }
        return response.json().then(function (payload) {
            if (response.ok && payload.ok) return removeWorkoutSubmission(record.id);
            record.status = response.status === 400 ? "failed" : "blocked";
            record.errors = payload.errors || [];
            record.updatedAt = Date.now();
            return writeWorkoutSubmission(record);
        });
    }).catch(function () {
        record.status = "pending";
        return writeWorkoutSubmission(record).then(function () { return false; });
    });
}

function broadcastWorkoutQueue(userId) {
    return self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(function (clients) {
        clients.forEach(function (client) {
            client.postMessage({ type: "WORKOUT_OFFLINE_QUEUE_UPDATED", userId: String(userId) });
        });
    });
}

function syncWorkoutQueue(userId) {
    return readWorkoutSubmissions().then(function (rows) {
        var pending = rows.filter(function (row) {
            return row.userId === String(userId) && row.status !== "failed";
        }).sort(function (first, second) { return first.createdAt - second.createdAt; });
        return pending.reduce(function (chain, record) {
            return chain.then(function (keepGoing) {
                if (!keepGoing) return false;
                record.status = "sending";
                return writeWorkoutSubmission(record).then(function () {
                    return sendWorkoutSubmission(record);
                }).then(function (result) { return result !== false; });
            });
        }, Promise.resolve(true));
    }).then(function () { return broadcastWorkoutQueue(userId); });
}

self.addEventListener("sync", function (event) {
    if (event.tag !== "workout-sessions") return;
    event.waitUntil(getActiveUser().then(function (userId) {
        return userId ? syncWorkoutQueue(userId) : undefined;
    }));
});

self.addEventListener("message", function (event) {
    var data = event.data || {};
    if (data.type === "WORKOUT_OFFLINE_SET_USER" && data.userId) {
        event.waitUntil(Promise.all([
            setActiveUser(data.userId),
            cacheStaticAssets(data.assets)
        ]).then(function () {
            var pageUrl = data.pageUrl || new URL(WORKOUT_PAGE_PATH, self.location.origin).href;
            return fetch(pageUrl, { credentials: "include" }).then(function (response) {
                return cacheWorkoutPage({ url: pageUrl }, response);
            }).catch(function () {});
        }));
        return;
    }
    if (data.type === "WORKOUT_OFFLINE_QUEUE_CHANGED" && data.userId) {
        event.waitUntil(broadcastWorkoutQueue(data.userId));
        return;
    }
    if (data.type === "WORKOUT_OFFLINE_CLEAR_USER" && data.userId) {
        var cacheName = WORKOUT_PAGE_CACHE + String(data.userId);
        event.waitUntil(Promise.all([
            caches.delete(cacheName),
            getActiveUser().then(function (activeUser) {
                return activeUser === String(data.userId)
                    ? caches.open(WORKOUT_META_CACHE).then(function (cache) { return cache.delete(WORKOUT_META_URL); })
                    : undefined;
            })
        ]));
    }
});
