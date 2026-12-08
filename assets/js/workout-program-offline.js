(function () {
    "use strict";

    var root = document.querySelector("[data-workout-offline-user]");
    if (!root) return;

    var userId = String(root.getAttribute("data-workout-offline-user") || "");
    var dbPromise;
    var databaseName = "egofit-workout-offline-v1";

    function openDatabase() {
        if (dbPromise) return dbPromise;
        dbPromise = new Promise(function (resolve, reject) {
            if (!window.indexedDB) {
                reject(new Error("مرورگر شما ذخیره‌سازی آفلاین را پشتیبانی نمی‌کند."));
                return;
            }
            var request = window.indexedDB.open(databaseName, 1);
            request.onupgradeneeded = function () {
                var db = request.result;
                if (!db.objectStoreNames.contains("submissions")) {
                    db.createObjectStore("submissions", { keyPath: "id" });
                }
                if (!db.objectStoreNames.contains("meta")) {
                    db.createObjectStore("meta", { keyPath: "key" });
                }
            };
            request.onsuccess = function () { resolve(request.result); };
            request.onerror = function () { reject(request.error || new Error("ذخیره‌سازی آفلاین در دسترس نیست.")); };
        });
        return dbPromise;
    }

    function storeRequest(storeName, mode, operation) {
        return openDatabase().then(function (db) {
            return new Promise(function (resolve, reject) {
                var transaction = db.transaction(storeName, mode);
                var store = transaction.objectStore(storeName);
                var request = operation(store);
                request.onsuccess = function () { resolve(request.result); };
                request.onerror = function () { reject(request.error || new Error("ذخیره‌سازی انجام نشد.")); };
                transaction.onabort = function () { reject(transaction.error || new Error("ذخیره‌سازی انجام نشد.")); };
            });
        });
    }

    function allSubmissions() {
        return storeRequest("submissions", "readonly", function (store) { return store.getAll(); });
    }

    function putSubmission(record) {
        return storeRequest("submissions", "readwrite", function (store) { return store.put(record); });
    }

    function deleteSubmission(id) {
        return storeRequest("submissions", "readwrite", function (store) { return store.delete(id); });
    }

    function makeKey() {
        if (window.crypto && typeof window.crypto.randomUUID === "function") return window.crypto.randomUUID();
        return "ws-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2);
    }

    function ensureKey(form) {
        var input = form.querySelector('[name="workout_session_idempotency_key"]');
        if (input && !input.value) input.value = makeKey();
        return input ? input.value : makeKey();
    }

    function notifyWorker(record) {
        if (!navigator.serviceWorker || !navigator.serviceWorker.controller) return;
        navigator.serviceWorker.controller.postMessage({ type: "WORKOUT_OFFLINE_QUEUE_CHANGED", userId: userId, submissionId: record && record.id });
    }

    function queueForm(form) {
        if (!form.reportValidity()) return Promise.resolve(false);
        var key = ensureKey(form);
        var values = Array.from(new FormData(form).entries()).map(function (entry) {
            return [entry[0], String(entry[1])];
        });
        var record = {
            id: userId + ":" + key,
            userId: userId,
            dayId: String((new FormData(form)).get("day_id") || ""),
            action: form.action,
            entries: values,
            status: "pending",
            createdAt: Date.now()
        };
        return putSubmission(record).then(function () {
            notifyWorker(record);
            requestBackgroundSync();
            return record;
        });
    }

    function requestBackgroundSync() {
        if (!navigator.serviceWorker) return;
        navigator.serviceWorker.ready.then(function (registration) {
            if (registration.sync && registration.sync.register) {
                registration.sync.register("workout-sessions").catch(function () {});
            }
        }).catch(function () {});
    }

    function formForDay(dayId) {
        return Array.from(document.querySelectorAll(".workout-performance-form")).find(function (form) {
            var field = form.querySelector('[name="day_id"]');
            return field && field.value === String(dayId);
        });
    }

    function applyEntries(form, entries) {
        form.reset();
        form.querySelectorAll('input[type="checkbox"]').forEach(function (input) { input.checked = false; });
        entries.forEach(function (entry) {
            if (entry[0] === "csrfmiddlewaretoken" || entry[0] === "workout_session_idempotency_key") return;
            var escapedName = window.CSS && CSS.escape ? CSS.escape(entry[0]) : entry[0].replace(/(["\\])/g, "\\$1");
            var fields = form.querySelectorAll('[name="' + escapedName + '"]');
            fields.forEach(function (field) {
                if (field.type === "checkbox") field.checked = true;
                else field.value = entry[1];
            });
        });
        ensureKey(form);
    }

    function renderQueues() {
        allSubmissions().then(function (rows) {
            document.querySelectorAll("[data-workout-queue]").forEach(function (box) { box.replaceChildren(); });
            rows.filter(function (row) { return row.userId === userId; }).forEach(function (row) {
                var form = formForDay(row.dayId);
                var box = form && form.querySelector("[data-workout-queue]");
                if (!box) return;
                var card = document.createElement("div");
                card.className = "workout-offline-queue__item" + (row.status === "failed" ? " is-error" : "");
                var message = document.createElement("span");
                message.textContent = row.status === "failed"
                    ? "یک رکورد به اصلاح نیاز دارد و در دستگاه نگه داشته شده است."
                    : (row.status === "blocked" ? "ارسال رکورد منتظر اتصال یا ورود دوباره است." : "رکورد روی دستگاه ذخیره شده و منتظر ارسال است.");
                card.appendChild(message);
                if (row.status === "failed" && row.errors && row.errors.length) {
                    var errors = document.createElement("ul");
                    row.errors.forEach(function (error) {
                        var item = document.createElement("li");
                        item.textContent = error.message || "مقدار ثبت‌شده نیاز به اصلاح دارد.";
                        errors.appendChild(item);
                    });
                    card.appendChild(errors);
                }
                if (row.status === "failed") {
                    var edit = document.createElement("button");
                    edit.type = "button";
                    edit.textContent = "بارگذاری برای اصلاح";
                    edit.addEventListener("click", function () {
                        applyEntries(form, row.entries || []);
                        deleteSubmission(row.id).then(renderQueues);
                        var feedback = form.querySelector("[data-workout-feedback]");
                        if (feedback) {
                            feedback.classList.add("is-visible");
                            feedback.replaceChildren();
                            var title = document.createElement("strong");
                            title.textContent = "مقادیر در فرم بارگذاری شدند؛ خطاها را اصلاح و دوباره ثبت کنید.";
                            feedback.appendChild(title);
                            if (row.errors && row.errors.length) {
                                var errorList = document.createElement("ul");
                                row.errors.forEach(function (error) {
                                    var errorItem = document.createElement("li");
                                    errorItem.textContent = error.message || "مقدار ثبت‌شده نیاز به اصلاح دارد.";
                                    errorList.appendChild(errorItem);
                                });
                                feedback.appendChild(errorList);
                            }
                        }
                        var firstField = form.querySelector(":invalid") || form.querySelector("input:not([type=hidden]), textarea");
                        if (firstField) firstField.focus({ preventScroll: true });
                    });
                    card.appendChild(edit);
                }
                var remove = document.createElement("button");
                remove.type = "button";
                remove.textContent = "حذف از صف";
                remove.addEventListener("click", function () { deleteSubmission(row.id).then(renderQueues); });
                card.appendChild(remove);
                box.appendChild(card);
            });
        }).catch(function () {});
    }

    function sendRecord(record) {
        var body = new URLSearchParams();
        (record.entries || []).forEach(function (entry) { body.append(entry[0], entry[1]); });
        return fetch(record.action, {
            method: "POST",
            body: body,
            credentials: "same-origin",
            headers: { "X-Requested-With": "XMLHttpRequest", "Accept": "application/json" }
        }).then(function (response) {
            var contentType = response.headers.get("content-type") || "";
            if (!contentType.includes("application/json")) {
                throw new Error("پاسخ سرور قابل خواندن نبود.");
            }
            return response.json().then(function (payload) {
                if (response.ok && payload.ok) return deleteSubmission(record.id);
                record.status = response.status === 400 ? "failed" : "blocked";
                record.errors = payload.errors || [];
                record.updatedAt = Date.now();
                return putSubmission(record);
            });
        }).catch(function () {
            record.status = "pending";
            return putSubmission(record).then(function () { return false; });
        });
    }

    function syncQueue() {
        return allSubmissions().then(function (rows) {
            return rows.filter(function (row) { return row.userId === userId && row.status !== "failed"; })
                .sort(function (first, second) { return first.createdAt - second.createdAt; })
                .reduce(function (chain, row) {
                    return chain.then(function (keepGoing) {
                        if (!keepGoing) return false;
                        row.status = "sending";
                        return putSubmission(row).then(function () { return sendRecord(row); }).then(function (result) {
                            return result !== false;
                        });
                    });
                }, Promise.resolve(true));
        }).then(function () {
            renderQueues();
            return allSubmissions();
        });
    }

    function clearUserData() {
        return allSubmissions().then(function (rows) {
            return Promise.all(rows.filter(function (row) { return row.userId === userId; }).map(function (row) {
                return deleteSubmission(row.id);
            }));
        }).then(function () {
            if (navigator.serviceWorker && navigator.serviceWorker.controller) {
                navigator.serviceWorker.controller.postMessage({ type: "WORKOUT_OFFLINE_CLEAR_USER", userId: userId });
            }
        });
    }

    window.WorkoutOffline = {
        ensureKey: ensureKey,
        queueForm: queueForm,
        syncQueue: syncQueue,
        renderQueues: renderQueues,
        clearUserData: clearUserData
    };

    document.addEventListener("DOMContentLoaded", function () {
        var workerUrl = root.getAttribute("data-workout-worker-url");
        var capability = document.querySelector("[data-workout-offline-capability]");
        var canOpenOffline = Boolean(window.indexedDB && navigator.serviceWorker && window.isSecureContext);
        if (capability) {
            capability.textContent = canOpenOffline
                ? "برنامه پس از یک بار بارگیری آنلاین برای مشاهده و ثبت آفلاین آماده می‌شود."
                : "ذخیره و مشاهدهٔ آفلاین در این مرورگر یا این اتصال در دسترس نیست.";
            capability.classList.toggle("is-unavailable", !canOpenOffline);
        }
        if ("serviceWorker" in navigator && workerUrl && window.isSecureContext) {
            navigator.serviceWorker.register(workerUrl, { scope: "/accounts/profile/workout-programs/" }).then(function (registration) {
                return navigator.serviceWorker.ready.then(function () {
                    var worker = navigator.serviceWorker.controller || registration.active;
                    if (worker) {
                        worker.postMessage({
                            type: "WORKOUT_OFFLINE_SET_USER",
                            userId: userId,
                            pageUrl: window.location.href,
                            assets: Array.from(document.querySelectorAll('link[rel="stylesheet"][href], script[src], img[src]'))
                                .map(function (element) { return element.href || element.src; })
                        });
                    }
                    requestBackgroundSync();
                });
            }).catch(function () {});
        }
        renderQueues();
        if (navigator.onLine) syncQueue();
        window.addEventListener("online", syncQueue);
        if (navigator.serviceWorker) {
            navigator.serviceWorker.addEventListener("message", function (event) {
                if (event.data && event.data.userId === userId && event.data.type === "WORKOUT_OFFLINE_QUEUE_UPDATED") renderQueues();
            });
        }
        document.addEventListener("click", function (event) {
            var logoutLink = event.target.closest('a[href$="/logout/"]');
            if (!logoutLink) return;
            event.preventDefault();
            var destination = logoutLink.href;
            clearUserData().finally(function () { window.location.assign(destination); });
        });
    });
})();
