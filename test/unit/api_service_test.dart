import 'dart:convert';

import 'package:aidora/services/api_service.dart';
import 'package:aidora/services/auth_storage.dart';
import 'package:aidora/services/token_manager.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _MemoryTokenStore implements AuthTokenStore {
  final Map<String, String> _values = {};

  @override
  Future<String?> read(String key) async => _values[key];

  @override
  Future<void> write(String key, String value) async {
    _values[key] = value;
  }

  @override
  Future<void> delete(String key) async {
    _values.remove(key);
  }
}

String _futureJwt() {
  final payload = base64Url.encode(
    utf8.encode(
      jsonEncode({
        'exp': DateTime.now().millisecondsSinceEpoch ~/ 1000 + 3600,
      }),
    ),
  );
  return 'header.$payload.signature';
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('HTTP authentication status handling', () {
    late ApiService api;

    setUp(() {
      api = ApiService.instance;
    });

    test('refreshes only when the server returns 401 Unauthorized', () {
      expect(api.shouldRefreshForStatusCode(401), isTrue);
    });

    test('does not refresh on other client or server errors', () {
      for (final statusCode in [400, 403, 404, 409, 422, 429, 500, 503]) {
        expect(
          api.shouldRefreshForStatusCode(statusCode),
          isFalse,
          reason: 'HTTP $statusCode must not trigger token refresh',
        );
      }
    });

    test('a real authenticated 403 response preserves the session', () async {
      SharedPreferences.setMockInitialValues({});
      AuthStorage.setTokenStoreForTesting(_MemoryTokenStore());
      await AuthStorage.init();
      await AuthStorage.saveTokens(
        accessToken: _futureJwt(),
        refreshToken: 'test-refresh-token',
        role: 'volunteer',
      );

      var refreshCalls = 0;
      TokenManager.forceRefreshOverride = () async {
        refreshCalls++;
        return false;
      };

      api.client = MockClient((http.Request request) async {
        expect(request.headers['authorization'], startsWith('Bearer '));
        return http.Response(
          jsonEncode({'detail': 'You do not have permission.'}),
          403,
          headers: {'content-type': 'application/json'},
        );
      });

      try {
        final response =
            await api.get('/api/test/protected/', requiresAuth: true);

        expect(response.isSuccess, isFalse);
        expect(response.statusCode, 403);
        expect(refreshCalls, 0, reason: '403 must never trigger token refresh');
        expect(
          AuthStorage.isLoggedIn,
          isTrue,
          reason: 'a permission denial must not clear a valid local session',
        );
      } finally {
        TokenManager.forceRefreshOverride = null;
        api.resetClient();
        await AuthStorage.clear();
        AuthStorage.resetForTesting();
      }
    });
  });
}
