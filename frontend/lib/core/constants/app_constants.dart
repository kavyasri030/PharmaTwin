import 'package:flutter/foundation.dart';

class AppConstants {
  static const String envBaseUrl = String.fromEnvironment('API_BASE_URL', defaultValue: '');
  static const String defaultLanBaseUrl = 'http://10.130.212.70:8000/api/v1';

  static String get baseUrl {
    if (envBaseUrl.isNotEmpty) return envBaseUrl;
    if (kIsWeb) return 'http://127.0.0.1:8000/api/v1';
    if (defaultTargetPlatform == TargetPlatform.android) {
      return defaultLanBaseUrl;
    }
    return 'http://127.0.0.1:8000/api/v1';
  }

  static List<String> get candidateBaseUrls {
    final list = <String>[
      if (envBaseUrl.isNotEmpty) envBaseUrl,
      if (!kIsWeb && defaultTargetPlatform == TargetPlatform.android) ...[
        defaultLanBaseUrl,
        'http://10.0.2.2:8000/api/v1',
        'http://127.0.0.1:8000/api/v1',
      ],
      'http://127.0.0.1:8000/api/v1',
      'http://localhost:8000/api/v1',
    ];
    return list.toSet().toList();
  }

  static String wsUrlForBase(String apiBaseUrl) {
    final trimmed = apiBaseUrl.replaceAll(RegExp(r'/$'), '');
    final wsBase = trimmed
        .replaceFirst(RegExp(r'^https://'), 'wss://')
        .replaceFirst(RegExp(r'^http://'), 'ws://');
    return '$wsBase/ws/sync?client=app';
  }

  static const String appName = 'PharmaTwin AI';
  static const String appVersion = '1.0.0';

  // Storage Keys
  static const String kAccessToken = 'access_token';
  static const String kRefreshToken = 'refresh_token';
  static const String kUserId = 'user_id';
  static const String kUserEmail = 'user_email';
  static const String kUserRole = 'user_role';
  static const String kCustomBaseUrl = 'custom_api_base_url';

  // Timeouts
  static const int connectionTimeoutMs = 30000;
  static const int receiveTimeoutMs = 60000;

  // Pagination
  static const int defaultPageSize = 20;

  // Chart config
  static const int maxChartDataPoints = 50;

  // Risk thresholds
  static const double lowRiskThreshold = 0.3;
  static const double mediumRiskThreshold = 0.6;
  static const double highRiskThreshold = 0.8;

  // Stability score thresholds
  static const double excellentStability = 0.85;
  static const double goodStability = 0.65;
  static const double acceptableStability = 0.45;

  // Environmental limits
  static const double maxTemperatureC = 60.0;
  static const double minTemperatureC = -20.0;
  static const double maxHumidityPercent = 100.0;
  static const double minHumidityPercent = 0.0;

  // API Endpoints
  static const String authLogin = '/auth/login';
  static const String authRegister = '/auth/register';
  static const String authRefresh = '/auth/refresh';
  static const String authForgotPassword = '/auth/forgot-password';
  static const String authMe = '/auth/me';

  static const String batchesEndpoint = '/batches/';
  static const String predictionsEndpoint = '/predictions/';
  static const String simulationsEndpoint = '/simulations';
  static const String reportsEndpoint = '/reports/';
  static const String analyticsEndpoint = '/analytics';
  static const String adminEndpoint = '/admin';
  static const String calibrateEndpoint = '/ai/calibrate';
  static const String retrainEndpoint = '/admin/ai/retrain';
  static const String dashboardEndpoint = '/dashboard/summary';
}
