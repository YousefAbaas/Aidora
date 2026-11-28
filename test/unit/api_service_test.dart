import 'package:aidora/services/api_service.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('HTTP authentication status handling', () {
    final api = ApiService.instance;

    test('refreshes only when the server returns 401 Unauthorized', () {
      expect(api.shouldRefreshForStatusCode(401), isTrue);
    });

    test('does not refresh on 403 Forbidden', () {
      expect(api.shouldRefreshForStatusCode(403), isFalse);
    });

    test('does not refresh on other client or server errors', () {
      for (final statusCode in [400, 404, 409, 422, 429, 500, 503]) {
        expect(
          api.shouldRefreshForStatusCode(statusCode),
          isFalse,
          reason: 'HTTP $statusCode must not trigger token refresh',
        );
      }
    });
  });
}
