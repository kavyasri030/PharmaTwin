import 'package:firebase_auth/firebase_auth.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:google_sign_in/google_sign_in.dart';
import '../constants/app_constants.dart';
import '../network/api_client.dart';

final backendAuthenticatedProvider = StateProvider<bool>((ref) => false);

final authStateProvider = StreamProvider<User?>((ref) {
  try {
    return FirebaseAuth.instance.authStateChanges();
  } catch (_) {
    return Stream<User?>.value(null);
  }
});

final authServiceProvider = Provider<AuthService>((ref) {
  return AuthService(ref.read(apiClientProvider), ref);
});

final apiClientProvider = Provider<ApiClient>((ref) => ApiClient());

class AuthService {
  final ApiClient _apiClient;
  final Ref _ref;
  final GoogleSignIn _googleSignIn = GoogleSignIn(
    serverClientId:
        '471111716211-jc9nt8pvdkpa8im3ao804fdtfuqjg1ne.apps.googleusercontent.com',
  );
  final FlutterSecureStorage _storage = const FlutterSecureStorage();

  AuthService(this._apiClient, this._ref);

  FirebaseAuth get _firebaseAuth => FirebaseAuth.instance;

  Future<bool> restoreSession() async {
    try {
      final token = await _storage.read(key: AppConstants.kAccessToken);
      if (token != null && token.isNotEmpty) {
        final resp = await _apiClient.get(AppConstants.authMe);
        if (resp.statusCode == 200) {
          await _storage.write(
            key: AppConstants.kUserEmail,
            value: resp.data['email']?.toString() ?? '',
          );
          _ref.read(backendAuthenticatedProvider.notifier).state = true;
          return true;
        }
      }
    } catch (_) {}
    _ref.read(backendAuthenticatedProvider.notifier).state = false;
    return false;
  }

  Future<void> signInWithEmail(String email, String password) async {
    final resp = await _apiClient.post('/auth/email-login', data: {
      'email': email,
      'password': password,
    });
    await _saveTokenResponse(Map<String, dynamic>.from(resp.data as Map));
    _ref.read(backendAuthenticatedProvider.notifier).state = true;
  }

  Future<void> signUpWithEmail(
    String email,
    String password,
    String name,
    String role,
  ) async {
    await _apiClient.post('/auth/email-register', data: {
      'name': name,
      'email': email,
      'password': password,
      'role': role,
    });
  }

  Future<UserCredential> signInWithGoogle() async {
    final googleUser = await _googleSignIn.signIn();
    if (googleUser == null) throw Exception('Google sign in cancelled');

    final googleAuth = await googleUser.authentication;
    final credential = GoogleAuthProvider.credential(
      accessToken: googleAuth.accessToken,
      idToken: googleAuth.idToken,
    );

    final userCredential = await _firebaseAuth.signInWithCredential(credential);
    final idToken = await userCredential.user?.getIdToken();
    if (idToken != null) {
      await _exchangeFirebaseToken(idToken);
    }
    _ref.read(backendAuthenticatedProvider.notifier).state = true;
    return userCredential;
  }

  Future<void> _saveTokenResponse(Map<String, dynamic> data) async {
    await _storage.write(
      key: AppConstants.kAccessToken,
      value: data['access_token']?.toString() ?? '',
    );
    await _storage.write(
      key: AppConstants.kRefreshToken,
      value: data['refresh_token']?.toString() ?? '',
    );
    await _storage.write(
      key: AppConstants.kUserRole,
      value: data['role']?.toString() ?? 'researcher',
    );
    await _storage.write(
      key: AppConstants.kUserEmail,
      value: data['email']?.toString() ?? '',
    );
  }

  Future<void> _exchangeFirebaseToken(String idToken) async {
    final response = await _apiClient.post(AppConstants.authLogin, data: {
      'id_token': idToken,
    });
    await _saveTokenResponse(Map<String, dynamic>.from(response.data as Map));
  }

  Future<void> sendPasswordResetEmail(String email) async {
    await _firebaseAuth.sendPasswordResetEmail(email: email);
  }

  Future<void> signOut() async {
    _ref.read(backendAuthenticatedProvider.notifier).state = false;
    try {
      await _firebaseAuth.signOut();
      await _googleSignIn.signOut();
    } catch (_) {}
    try {
      await _storage.deleteAll();
    } catch (_) {}
  }

  User? get currentUser {
    try {
      return _firebaseAuth.currentUser;
    } catch (_) {
      return null;
    }
  }

  Future<String?> getUserEmail() async {
    try {
      return currentUser?.email ?? await _storage.read(key: AppConstants.kUserEmail);
    } catch (_) {
      return null;
    }
  }

  Future<String?> getUserRole() async {
    try {
      return await _storage.read(key: AppConstants.kUserRole);
    } catch (_) {
      return null;
    }
  }
}
