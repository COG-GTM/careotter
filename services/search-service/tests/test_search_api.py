"""Tests for search API endpoints."""

from __future__ import annotations


class TestSearchEndpoint:
    """Tests for GET /api/v1/search/."""

    def test_search_requires_query(self, client):
        """Search without 'q' returns 400."""
        response = client.get("/api/v1/search/")
        assert response.status_code == 400
        data = response.get_json()
        assert "error" in data

    def test_search_with_query(self, client, mock_meilisearch_client):
        """Search with a valid query returns results."""
        doc_result = {
            "estimatedTotalHits": 1,
            "hits": [
                {
                    "id": "doc-1",
                    "title": "Test Document",
                    "content": "Some content here",
                    "type": "document",
                    "owner_id": "user-1",
                    "tags": ["test"],
                    "_formatted": {
                        "title": "Test Document",
                        "content": "Some <em>content</em> here",
                    },
                }
            ],
        }
        mock_meilisearch_client.http.post.return_value = {
            "results": [doc_result, {"estimatedTotalHits": 0, "hits": []}]
        }

        response = client.get("/api/v1/search/?q=test")
        assert response.status_code == 200
        data = response.get_json()
        assert data["total"] >= 1
        assert len(data["results"]) >= 1
        assert data["query"] == "test"

    def test_search_queries_both_indices_in_one_request(self, client, mock_meilisearch_client):
        """An untyped search sends one multi-search request covering both indices."""
        import meilisearch

        mock_meilisearch_client.config = meilisearch.config.Config("http://meili.test")
        mock_meilisearch_client.http.post.return_value = {
            "results": [
                {"estimatedTotalHits": 3, "hits": [{"id": "d1", "title": "Doc", "type": "document"}]},
                {"estimatedTotalHits": 2, "hits": [{"id": "f1", "name": "file.pdf", "type": "file"}]},
            ]
        }

        response = client.get("/api/v1/search/?q=test", headers={"X-User-ID": "user-1"})
        assert response.status_code == 200
        data = response.get_json()
        assert data["total"] == 5
        assert [r["id"] for r in data["results"]] == ["d1", "f1"]
        mock_meilisearch_client.http.post.assert_called_once()
        assert mock_meilisearch_client.http.post.call_args.args[0] == "multi-search"
        queries = mock_meilisearch_client.http.post.call_args.kwargs["body"]["queries"]
        assert [q["indexUid"] for q in queries] == ["test-otterworks-documents", "test-otterworks-files"]
        assert all(q["q"] == "test" and q["filter"] == 'owner_id = "user-1"' for q in queries)

    def test_search_invalid_filter_returns_400(self, client, mock_meilisearch_client):
        """A MeiliSearch API error from the multi-search maps to a 400."""
        import meilisearch

        response_mock = type("R", (), {"status_code": 400, "text": '{"message": "bad filter"}'})()
        mock_meilisearch_client.http.post.side_effect = meilisearch.errors.MeilisearchApiError(
            "bad filter", response_mock
        )

        response = client.get("/api/v1/search/?q=test")
        assert response.status_code == 400
        assert "Invalid search filter" in response.get_json()["error"]

    def test_search_with_type_filter(self, client, mock_meilisearch_client):
        """Search with type filter queries only the files index."""
        mock_meilisearch_client.http.post.return_value = {
            "results": [{"estimatedTotalHits": 1, "hits": [{"id": "f1", "name": "file.pdf", "type": "file"}]}]
        }

        response = client.get("/api/v1/search/?q=test&type=file")
        assert response.status_code == 200
        assert [r["id"] for r in response.get_json()["results"]] == ["f1"]
        queries = mock_meilisearch_client.http.post.call_args.kwargs["body"]["queries"]
        assert [q["indexUid"] for q in queries] == ["test-otterworks-files"]
        assert queries[0]["filter"] == 'type = "file"'

    def test_search_pagination(self, client, mock_meilisearch_client):
        """Untyped pagination fetches page * size from each index and slices the merged hits."""
        docs = [{"id": f"d{i}", "title": "Doc", "type": "document"} for i in range(15)]
        files = [{"id": f"f{i}", "name": "file.pdf", "type": "file"} for i in range(10)]
        mock_meilisearch_client.http.post.return_value = {
            "results": [{"estimatedTotalHits": 15, "hits": docs}, {"estimatedTotalHits": 10, "hits": files}]
        }

        response = client.get("/api/v1/search/?q=test&page=2&size=10")
        assert response.status_code == 200
        data = response.get_json()
        assert data["page"] == 2
        assert data["page_size"] == 10
        assert data["total"] == 25
        assert [r["id"] for r in data["results"]] == [f"d{i}" for i in range(10, 15)] + [f"f{i}" for i in range(5)]
        queries = mock_meilisearch_client.http.post.call_args.kwargs["body"]["queries"]
        assert all(q["limit"] == 20 and q["offset"] == 0 for q in queries)

    def test_search_invalid_page(self, client):
        """Search with non-numeric page returns 400."""
        response = client.get("/api/v1/search/?q=test&page=not-a-number")
        assert response.status_code == 400


class TestSuggestEndpoint:
    """Tests for GET /api/v1/search/suggest."""

    def test_suggest_short_query(self, client):
        """Suggest with query shorter than 2 chars returns empty."""
        response = client.get("/api/v1/search/suggest?q=a")
        assert response.status_code == 200
        data = response.get_json()
        assert data["suggestions"] == []

    def test_suggest_with_prefix(self, client, mock_meilisearch_client):
        """Suggest with valid prefix returns suggestions."""
        mock_index = mock_meilisearch_client.index.return_value
        mock_index.search.return_value = {
            "estimatedTotalHits": 2,
            "hits": [
                {"title": "Test Doc 1"},
                {"title": "Test Doc 2"},
            ],
        }

        response = client.get("/api/v1/search/suggest?q=te")
        assert response.status_code == 200
        data = response.get_json()
        assert len(data["suggestions"]) >= 1

    def test_suggest_empty_query(self, client):
        """Suggest with empty query returns empty list."""
        response = client.get("/api/v1/search/suggest?q=")
        assert response.status_code == 200
        data = response.get_json()
        assert data["suggestions"] == []


class TestAdvancedSearchEndpoint:
    """Tests for POST /api/v1/search/advanced."""

    def test_advanced_search_with_filters(self, client, mock_meilisearch_client):
        """Advanced search with multiple filters."""
        mock_index = mock_meilisearch_client.index.return_value
        mock_index.search.return_value = {
            "estimatedTotalHits": 0,
            "hits": [],
        }

        response = client.post(
            "/api/v1/search/advanced",
            json={
                "q": "report",
                "type": "document",
                "owner_id": "user-1",
                "tags": ["finance"],
                "date_from": "2024-01-01",
                "date_to": "2024-12-31",
                "page": 1,
                "size": 10,
            },
        )
        assert response.status_code == 200
        data = response.get_json()
        assert "results" in data
        assert "total" in data

    def test_advanced_search_empty_body(self, client, mock_meilisearch_client):
        """Advanced search with empty body still works (match_all)."""
        mock_index = mock_meilisearch_client.index.return_value
        mock_index.search.return_value = {
            "estimatedTotalHits": 0,
            "hits": [],
        }

        response = client.post("/api/v1/search/advanced", json={})
        assert response.status_code == 200


class TestAnalyticsEndpoint:
    """Tests for GET /api/v1/search/analytics."""

    def test_analytics_returns_data(self, client):
        """Analytics endpoint returns analytics data."""
        response = client.get("/api/v1/search/analytics")
        assert response.status_code == 200
        data = response.get_json()
        assert "popular_queries" in data
        assert "zero_result_queries" in data
        assert "total_searches" in data
        assert "avg_results_per_query" in data
