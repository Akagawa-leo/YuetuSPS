"""Offline contract tests for the opt-in official DeepSeek P2 transport."""

import json
import unittest
from unittest.mock import patch

from assessment.p2_deepseek import DeepSeekModel
from assessment.p2_review import ModelResponseError, ModelTransportError


class FakeResponse:
    def __init__(self, status, data):
        self.status = status
        self._data = data

    def read(self, size):
        return self._data[:size]


class FakeConnection:
    def __init__(self, response=None, connection_error=None, **kwargs):
        self.response = response
        self.connection_error = connection_error
        self.kwargs = kwargs
        self.request_args = None
        self.closed = False

    def request(self, method, path, body=None, headers=None):
        self.request_args = (method, path, body, headers)

    def getresponse(self):
        if self.connection_error is not None:
            raise self.connection_error
        return self.response

    def close(self):
        self.closed = True


def envelope(content):
    return json.dumps({"choices": [{"message": {"content": content}}]}).encode("utf-8")


class DeepSeekTransportTests(unittest.TestCase):
    def test_only_known_models_and_no_key_fails_before_network(self):
        with self.assertRaises(ValueError):
            DeepSeekModel(model="unapproved")
        model = DeepSeekModel(env={})
        with patch("assessment.p2_deepseek.http.client.HTTPSConnection") as connection:
            with self.assertRaises(ModelTransportError):
                model("review", {"stage": "review"})
            connection.assert_not_called()

    def test_valid_json_response_and_fixed_endpoint(self):
        conn = FakeConnection(FakeResponse(200, envelope(json.dumps({"queries": []}))))
        model = DeepSeekModel(model="deepseek-flash", env={"DEEPSEEK_API_KEY": "test-key"})
        with patch("assessment.p2_deepseek.http.client.HTTPSConnection", return_value=conn):
            out = model("review", {"stage": "review"})
        self.assertEqual(out, {"queries": []})
        method, path, body, headers = conn.request_args
        self.assertEqual(method, "POST")
        self.assertEqual(path, "/v1/chat/completions")
        request = json.loads(body)
        self.assertEqual(request["model"], "deepseek-flash")
        self.assertEqual(request["response_format"], {"type": "json_object"})
        self.assertFalse(request["stream"])
        self.assertEqual(headers["Authorization"], "Bearer test-key")
        self.assertTrue(conn.closed)

    def test_http_402_rejected_and_closed(self):
        conn = FakeConnection(FakeResponse(402, b'{"error":"insufficient_balance"}'))
        model = DeepSeekModel(env={"DEEPSEEK_API_KEY": "test-key"})
        with patch("assessment.p2_deepseek.http.client.HTTPSConnection", return_value=conn):
            with self.assertRaises(ModelTransportError) as caught:
                model("review", {})
        self.assertIn("402", str(caught.exception))
        self.assertTrue(conn.closed)

    def test_invalid_content_is_response_error_not_success(self):
        conn = FakeConnection(FakeResponse(200, envelope("<not-json>")))
        model = DeepSeekModel(env={"DEEPSEEK_API_KEY": "test-key"})
        with patch("assessment.p2_deepseek.http.client.HTTPSConnection", return_value=conn):
            with self.assertRaises(ModelResponseError):
                model("review", {})
        self.assertTrue(conn.closed)


if __name__ == "__main__":
    unittest.main()
