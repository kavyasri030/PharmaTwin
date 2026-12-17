import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../constants/app_constants.dart';

class ApiClient {
  late final Dio _dio;
  final FlutterSecureStorage _storage = const FlutterSecureStorage();
  String _activeBaseUrl = AppConstants.baseUrl;
  bool _resolved = false;

  ApiClient() {
    _dio = Dio(BaseOptions(
      baseUrl: _activeBaseUrl,
      connectTimeout: const Duration(seconds: 30),
      receiveTimeout: const Duration(seconds: 90),
      headers: {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
      },
    ));

    _dio.interceptors.addAll([
      _AuthInterceptor(_storage, () => _activeBaseUrl),
      _ErrorInterceptor(),
      LogInterceptor(
        requestBody: false,
        responseBody: false,
        logPrint: (obj) => debugPrint(obj.toString()),
      ),
    ]);
  }

  Dio get dio => _dio;
  String get activeBaseUrl => _activeBaseUrl;

  Future<String> resolveBaseUrl({bool force = false}) async {
    if (_resolved && !force) return _activeBaseUrl;
    final candidates = <String>[];

    try {
      final prefs = await SharedPreferences.getInstance();
      final custom = prefs.getString(AppConstants.kCustomBaseUrl);
      if (custom != null && custom.trim().isNotEmpty) {
        candidates.add(custom.trim().replaceAll(RegExp(r'/$'), ''));
      }
    } catch (_) {}

    candidates.addAll(AppConstants.candidateBaseUrls);

    final probeDio = Dio(BaseOptions(
      connectTimeout: const Duration(milliseconds: 1800),
      receiveTimeout: const Duration(milliseconds: 1800),
    ));

    for (final url in candidates.toSet()) {
      try {
        final resp = await probeDio.get('$url/health');
        if (resp.statusCode == 200) {
          _activeBaseUrl = url;
          _dio.options.baseUrl = url;
          _resolved = true;
          return _activeBaseUrl;
        }
      } catch (_) {}
    }

    _resolved = true;
    return _activeBaseUrl;
  }

  Future<void> setCustomBaseUrl(String url) async {
    final normalized = url.trim().replaceAll(RegExp(r'/$'), '');
    if (normalized.isEmpty) return;
    _activeBaseUrl = normalized;
    _dio.options.baseUrl = normalized;
    _resolved = true;
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(AppConstants.kCustomBaseUrl, normalized);
    } catch (_) {}
  }

  Future<Response> get(String path, {Map<String, dynamic>? queryParams}) async {
    await resolveBaseUrl();
    return _dio.get(path, queryParameters: queryParams);
  }

  Future<Response> post(String path, {dynamic data, Map<String, dynamic>? queryParams}) async {
    await resolveBaseUrl();
    return _dio.post(path, data: data, queryParameters: queryParams);
  }

  Future<Response> put(String path, {dynamic data}) async {
    await resolveBaseUrl();
    return _dio.put(path, data: data);
  }

  Future<Response> patch(String path, {dynamic data, Map<String, dynamic>? queryParams}) async {
    await resolveBaseUrl();
    return _dio.patch(path, data: data, queryParameters: queryParams);
  }

  Future<Response> delete(String path) async {
    await resolveBaseUrl();
    return _dio.delete(path);
  }

  Future<Response> upload(String path, FormData formData) async {
    await resolveBaseUrl();
    return _dio.post(path, data: formData);
  }
}

class _AuthInterceptor extends Interceptor {
  final FlutterSecureStorage _storage;
  final String Function() _getBaseUrl;

  _AuthInterceptor(this._storage, this._getBaseUrl);

  @override
  void onRequest(RequestOptions options, RequestInterceptorHandler handler) async {
    try {
      final token = await _storage.read(key: 'access_token');
      if (token != null && token.isNotEmpty) {
        options.headers['Authorization'] = 'Bearer $token';
      }
    } catch (_) {}
    handler.next(options);
  }

  @override
  void onError(DioException err, ErrorInterceptorHandler handler) async {
    if (err.response?.statusCode == 401) {
      try {
        final refreshToken = await _storage.read(key: 'refresh_token');
        if (refreshToken != null) {
          final dio = Dio();
          final response = await dio.post(
            '${_getBaseUrl()}/auth/refresh',
            data: {'refresh_token': refreshToken},
          );
          final newToken = response.data['access_token'];
          await _storage.write(key: 'access_token', value: newToken);

          err.requestOptions.headers['Authorization'] = 'Bearer $newToken';
          final cloneReq = await dio.fetch(err.requestOptions);
          return handler.resolve(cloneReq);
        }
      } catch (_) {
        try {
          await _storage.deleteAll();
        } catch (_) {}
      }
    }
    handler.next(err);
  }
}

class _ErrorInterceptor extends Interceptor {
  @override
  void onError(DioException err, ErrorInterceptorHandler handler) {
    String message;

    switch (err.type) {
      case DioExceptionType.connectionTimeout:
      case DioExceptionType.sendTimeout:
      case DioExceptionType.receiveTimeout:
        message = 'Connection timeout. Please check your network.';
        break;
      case DioExceptionType.badResponse:
        final data = err.response?.data;
        if (data is Map && data['detail'] != null) {
          final detail = data['detail'];
          if (detail is List && detail.isNotEmpty) {
            message = detail
                .map((item) => item is Map ? (item['msg']?.toString() ?? 'Invalid input') : item.toString())
                .join(', ');
          } else {
            message = detail.toString();
          }
        } else {
          message = 'Server error occurred (${err.response?.statusCode}).';
        }
        break;
      case DioExceptionType.connectionError:
        message = 'Cannot connect to server. Check backend connection.';
        break;
      default:
        message = err.message ?? 'An unexpected error occurred.';
    }

    handler.next(DioException(
      requestOptions: err.requestOptions,
      response: err.response,
      type: err.type,
      message: message,
    ));
  }
}
