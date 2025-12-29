// Service Worker for 資產管理系統 PWA
const CACHE_NAME = 'asset-manager-v1';
const urlsToCache = [
    './',
    './index.html',
    './mobile.html',
    './manifest.json',
    'https://cdn.jsdelivr.net/npm/@stlite/mountable@0.63.1/build/stlite.css',
    'https://cdn.jsdelivr.net/npm/@stlite/mountable@0.63.1/build/stlite.js'
];

// 安裝 Service Worker
self.addEventListener('install', event => {
    event.waitUntil(
        caches.open(CACHE_NAME)
            .then(cache => {
                console.log('快取已開啟');
                return cache.addAll(urlsToCache);
            })
            .catch(err => {
                console.log('快取失敗:', err);
            })
    );
});

// 攔截請求
self.addEventListener('fetch', event => {
    event.respondWith(
        caches.match(event.request)
            .then(response => {
                // 快取命中，返回快取
                if (response) {
                    return response;
                }
                // 沒有快取，發送網路請求
                return fetch(event.request).then(response => {
                    // 檢查是否為有效回應
                    if (!response || response.status !== 200 || response.type !== 'basic') {
                        return response;
                    }
                    // 複製回應並快取
                    const responseToCache = response.clone();
                    caches.open(CACHE_NAME)
                        .then(cache => {
                            cache.put(event.request, responseToCache);
                        });
                    return response;
                });
            })
            .catch(() => {
                // 離線時返回離線頁面
                return caches.match('./mobile.html');
            })
    );
});

// 更新 Service Worker
self.addEventListener('activate', event => {
    event.waitUntil(
        caches.keys().then(cacheNames => {
            return Promise.all(
                cacheNames.map(cacheName => {
                    if (cacheName !== CACHE_NAME) {
                        console.log('刪除舊快取:', cacheName);
                        return caches.delete(cacheName);
                    }
                })
            );
        })
    );
});
