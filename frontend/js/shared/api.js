// API client: window.QA.api
// - sends the HttpOnly login cookie (credentials: 'include'); no token is ever read or stored here
// - turns every failure into one ApiError with a readable message and per-field errors
(function () {
  'use strict';

  var cfg = window.QA_CONFIG || {};

  function apiBase() {
    if (cfg.API_BASE_URL) return String(cfg.API_BASE_URL).replace(/\/+$/, '');
    var protocol = window.location.protocol === 'https:' ? 'https:' : 'http:';
    var host = window.location.hostname || 'localhost';
    return protocol + '//' + host + ':' + (cfg.API_PORT || 8000) + '/api/v1';
  }

  function ApiError(status, message, fields, extra) {
    this.name = 'ApiError';
    this.status = status;
    this.message = message;
    this.fields = fields || {};
    this.retryAfter = extra && extra.retryAfter ? extra.retryAfter : null;
  }
  ApiError.prototype = Object.create(Error.prototype);
  ApiError.prototype.constructor = ApiError;

  function cleanMessage(text) {
    return String(text || '')
      .replace(/^Value error,\s*/i, '')
      .replace(/^String should have at least (\d+) characters?$/i, 'Must be at least $1 characters.')
      .replace(/^String should have at most (\d+) characters?$/i, 'Must be at most $1 characters.')
      .replace(/^value is not a valid email address.*$/i, 'Enter a valid email address.')
      .replace(/^Field required$/i, 'This field is required.');
  }

  function parseError(status, data, response) {
    var detail = data && data.detail;
    var fields = {};
    var message = '';

    if (Array.isArray(detail)) {
      detail.forEach(function (item) {
        var loc = item && item.loc ? item.loc : [];
        var field = loc.length ? String(loc[loc.length - 1]) : '';
        var msg = cleanMessage(item && item.msg);
        if (field && field !== 'body' && !fields[field]) fields[field] = msg;
        if (!message) message = msg;
      });
    } else if (typeof detail === 'string') {
      message = detail;
    }

    if (!message) {
      if (status === 429) message = 'Too many requests. Please wait a moment and try again.';
      else if (status >= 500) message = 'The server had a problem. Please try again.';
      else message = 'Something went wrong. Please try again.';
    }

    var retry = response && response.headers ? parseInt(response.headers.get('Retry-After'), 10) : NaN;
    return new ApiError(status, message, fields, { retryAfter: isNaN(retry) ? null : retry });
  }

  function request(method, path, body, options) {
    options = options || {};

    var init = {
      method: method,
      credentials: 'include',
      headers: { 'Accept': 'application/json' }
    };

    if (body !== undefined && body !== null) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(body);
    }

    return fetch(apiBase() + path, init).then(function (response) {
      return response.text().then(function (text) {
        var data = null;
        if (text) {
          try { data = JSON.parse(text); } catch (e) { data = null; }
        }

        if (response.ok) return data;

        if (response.status === 401 && !options.skipAuthRedirect &&
            window.QA && window.QA.session && window.QA.session.handleUnauthorized) {
          window.QA.session.handleUnauthorized();
        }

        throw parseError(response.status, data, response);
      });
    }, function () {
      throw new ApiError(0, 'Cannot reach the QueryAgent server. Make sure the backend is running.', {});
    });
  }

  window.QA = window.QA || {};
  window.QA.api = {
    base: apiBase,
    ApiError: ApiError,
    get: function (path, options) { return request('GET', path, null, options); },
    post: function (path, body, options) { return request('POST', path, body === undefined ? {} : body, options); },
    put: function (path, body, options) { return request('PUT', path, body, options); },
    patch: function (path, body, options) { return request('PATCH', path, body, options); },
    del: function (path, options) { return request('DELETE', path, null, options); }
  };
})();
