import http from 'k6/http';
import ws from 'k6/ws';
import { check, sleep } from 'k6';

export const options = {
  stages: [
    { duration: '1m', target: 25 },
    { duration: '2m', target: 50 },
    { duration: '2m', target: 100 },
    { duration: '1m', target: 0 },
  ],
  thresholds: {
    http_req_failed: ['rate<0.01'],
    http_req_duration: ['p(95)<500', 'p(99)<1000'],
    'http_req_duration{endpoint:health}': ['p(95)<200'],
  },
};

const BASE_URL = __ENV.TECHROOM_BASE_URL || 'http://127.0.0.1:8000';

export default function () {
  const health = http.get(`${BASE_URL}/api/v1/health`, { tags: { endpoint: 'health' } });
  check(health, { 'health 200': (r) => r.status === 200 });

  const videos = http.get(`${BASE_URL}/api/v1/videos`);
  check(videos, { 'videos 200': (r) => r.status === 200 });

  const search = http.get(`${BASE_URL}/api/v1/videos?q=Distributed`);
  check(search, { 'search 200': (r) => r.status === 200 });

  sleep(0.5);
}
