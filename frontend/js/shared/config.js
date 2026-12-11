// QueryAgent frontend configuration.
//
// By default the API is expected on port 8000 of the SAME host name the page was
// opened from (for example http://localhost:8080 -> http://localhost:8000/api/v1).
// Using the same host name matters: the login cookie is only sent when the page
// and the API are on the same "site" (localhost with localhost, 127.0.0.1 with 127.0.0.1).
//
// To use a different backend (for example in deployment) set API_BASE_URL:
//   API_BASE_URL: 'https://api.example.com/api/v1'
window.QA_CONFIG = window.QA_CONFIG || {
  API_BASE_URL: '',
  API_PORT: 8000
};
