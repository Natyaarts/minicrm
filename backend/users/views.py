
from rest_framework import status, views, viewsets, generics, filters
from rest_framework.response import Response
from django.contrib.auth import authenticate, logout as django_logout
from .serializers import UserSerializer, RolePermissionSerializer
from .models import RolePermission, UserAuthToken
from rest_framework.permissions import IsAuthenticated, AllowAny
from .permissions import IsAdminOrSuperAdmin
from .authentication import get_token_ttl
from rest_framework.exceptions import PermissionDenied, ValidationError
from django.contrib.auth import get_user_model

from core.throttling import LoginRateThrottle, PasswordChangeRateThrottle
from rest_framework.throttling import ScopedRateThrottle
from .login_crypto import (
    CredentialPayloadError, EncryptedFieldsMixin, extract_sensitive_fields, issue_nonce, public_key_info,
)
from .user_claims import add_user_claims

User = get_user_model()


class LoginPublicKeyView(views.APIView):
    """GET /api/auth/public-key/ -> {public_key, kid, nonce} for encrypting credentials (see login_crypto)."""
    permission_classes = [AllowAny]
    authentication_classes = []  # a stale token in the client must not block fetching the key
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth_nonce'

    def get(self, request):
        public_key, kid = public_key_info()  # raises 503 if the key is not configured
        response = Response({'public_key': public_key, 'kid': kid, 'nonce': issue_nonce()})
        response['Cache-Control'] = 'no-store'
        return response


class LoginView(views.APIView):
    permission_classes = [AllowAny]
    authentication_classes = []  # No CSRF enforcement for public login endpoint
    throttle_classes = [LoginRateThrottle]

    def post(self, request):
        # Prevent credentials from being supplied via URL query parameters (VA-002)
        if request.query_params.get('password') or request.query_params.get('username'):
            return Response(
                {'error': 'Credentials must not be passed in URL query parameters.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            credentials = extract_sensitive_fields(request.data, ('username', 'password'))
        except CredentialPayloadError:
            return Response({'error': 'Invalid Credentials'}, status=status.HTTP_400_BAD_REQUEST)
        username = credentials.get('username')
        password = credentials.get('password')

        if not username or not password:
            return Response({'error': 'Invalid Credentials'}, status=status.HTTP_400_BAD_REQUEST)

        user = authenticate(username=username, password=password)
        
        if user:
            # Clear any pre-existing session to prevent session fixation / stale session reuse (VA-012)
            if hasattr(request, 'session') and request.session:
                request.session.flush()

            # Multi-Device Support: Create a fresh token for this session/device
            # without invalidating other active devices/phones.
            device_name = request.data.get('device_name', '') if isinstance(request.data, dict) else ''
            token = UserAuthToken.objects.create(user=user, device_name=str(device_name)[:255])
            serializer = UserSerializer(user, context={'request': request})
            ttl = get_token_ttl()
            ttl_seconds = int(ttl.total_seconds()) if ttl is not None else None

            user_data = serializer.data
            # user_claims: signed copy of the user's role/permissions for the clients' integrity check only
            return Response(add_user_claims({
                'token': token.key,
                'user': user_data,
                'expires_in': ttl_seconds
            }, user_data))
        return Response({'error': 'Invalid Credentials'}, status=status.HTTP_400_BAD_REQUEST)

class LogoutView(views.APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        """
        Invalidates ONLY the authenticated user's current session token and Django session on the server (VA-012).
        Other active device sessions for this user remain unaffected.
        """
        # 1. Server-side per-device UserAuthToken revocation
        if request.auth and isinstance(request.auth, UserAuthToken):
            request.auth.delete()
        elif request.auth and hasattr(request.auth, 'delete'):
            request.auth.delete()

        # 2. Server-side Django Session invalidation
        if hasattr(request, 'session') and request.session:
            request.session.flush()
        if request.user and request.user.is_authenticated:
            django_logout(request)

        return Response({'detail': 'Successfully logged out.'}, status=status.HTTP_200_OK)

class PasswordChangeView(views.APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [PasswordChangeRateThrottle]

    def post(self, request):
        """
        Allows authenticated users to securely change their password (VA-002 & VA-012).
        Requires old_password and new_password in request payload body.
        Revokes all existing session tokens across all devices for security, and issues
        a new token for the current active session.
        """
        if request.query_params.get('password') or request.query_params.get('old_password') or request.query_params.get('new_password'):
            return Response(
                {'error': 'Passwords must not be passed in URL query parameters.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        passwords = extract_sensitive_fields(request.data, ('old_password', 'new_password'))
        old_password = passwords.get('old_password')
        new_password = passwords.get('new_password')

        if not old_password or not new_password:
            return Response({'error': 'Old password and new password are required.'}, status=status.HTTP_400_BAD_REQUEST)

        user = request.user
        if not user.check_password(old_password):
            return Response({'error': 'Invalid current password.'}, status=status.HTTP_400_BAD_REQUEST)

        user.set_password(new_password)
        user.save()

        # Invalidate ALL existing tokens across all devices on password change for security
        UserAuthToken.objects.filter(user=user).delete()
        new_token = UserAuthToken.objects.create(user=user)

        # Invalidate any old Django session
        if hasattr(request, 'session') and request.session:
            request.session.flush()

        return Response({
            'status': 'Password changed successfully.',
            'token': new_token.key
        }, status=status.HTTP_200_OK)

class UserDetailView(views.APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        serializer = UserSerializer(request.user, context={'request': request})
        user_data = serializer.data
        # Plain fields unchanged (older apps keep working) plus the signed user_claims
        return Response(add_user_claims(dict(user_data), user_data))

class UserViewSet(EncryptedFieldsMixin, viewsets.ModelViewSet):
    serializer_class = UserSerializer
    permission_classes = [IsAdminOrSuperAdmin]
    filter_backends = [filters.SearchFilter]
    search_fields = ['username', 'email', 'first_name', 'last_name']

    def get_queryset(self):
        user = self.request.user
        if not (user.is_authenticated and (user.role in ['ADMIN', 'SUPER_ADMIN'] or user.is_superuser)):
            return User.objects.none()

        queryset = User.objects.all().order_by('-id')
        role = self.request.query_params.get('role')
        if role:
            if role == 'ADMIN':
                queryset = queryset.filter(role__in=['ADMIN', 'SUPER_ADMIN', 'ACADEMIC', 'ACADEMIC_COORDINATOR', 'SALES', 'MENTOR'])
            else:
                queryset = queryset.filter(role=role)
        return queryset.order_by('-id')

    def perform_create(self, serializer):
        req_user = self.request.user
        role = serializer.validated_data.get('role')
        if req_user.role == 'ADMIN' and not req_user.is_superuser:
            if role == 'SUPER_ADMIN' or serializer.validated_data.get('is_superuser'):
                raise PermissionDenied("Admins cannot create Super Admin or superuser accounts.")
        serializer.save()

    def perform_update(self, serializer):
        req_user = self.request.user
        target_user = serializer.instance
        if req_user.role == 'ADMIN' and not req_user.is_superuser:
            if target_user.role == 'SUPER_ADMIN':
                raise PermissionDenied("Admins cannot modify Super Admin accounts.")
            if serializer.validated_data.get('role') == 'SUPER_ADMIN':
                raise PermissionDenied("Admins cannot promote users to Super Admin.")
            if serializer.validated_data.get('is_superuser'):
                raise PermissionDenied("Admins cannot grant superuser status.")
        serializer.save()

    def perform_destroy(self, instance):
        req_user = self.request.user
        if instance == req_user:
            raise ValidationError("You cannot delete your own account.")
        if instance.role == 'SUPER_ADMIN' and req_user.role != 'SUPER_ADMIN' and not req_user.is_superuser:
            raise PermissionDenied("Only Super Admins can delete Super Admin accounts.")
        instance.delete()

class MentorListView(generics.ListAPIView):
    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None

    def get_queryset(self):
        return User.objects.filter(role='MENTOR')

class TeacherListView(generics.ListAPIView):
    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None

    def get_queryset(self):
        return User.objects.filter(role='TEACHER')

from core.permissions import DynamicRolePermission

class TeacherViewSet(EncryptedFieldsMixin, viewsets.ModelViewSet):
    serializer_class = UserSerializer
    module_name = 'ACADEMIC'

    def get_permissions(self):
        if self.action in ['list', 'retrieve']:
            return [IsAuthenticated()]
        return [DynamicRolePermission()]

    filter_backends = [filters.SearchFilter]
    search_fields = ['username', 'first_name', 'last_name', 'email']

    def get_queryset(self):
        # Allow TEACHER, MENTOR, and ACADEMIC roles to be listed as "Faculty" in the Academic Module
        return User.objects.filter(role__in=['TEACHER', 'MENTOR', 'ACADEMIC', 'ACADEMIC_COORDINATOR']).order_by('-id')

    def perform_create(self, serializer):
        # Force role to TEACHER and set a default password if not provided
        user = serializer.save(role='TEACHER')
        if not user.password:
            user.set_password('welcome123')
            user.save()

class RolePermissionViewSet(viewsets.ModelViewSet):
    queryset = RolePermission.objects.all()
    serializer_class = RolePermissionSerializer
    permission_classes = [IsAdminOrSuperAdmin]

    def get_queryset(self):
        user = self.request.user
        if not (user.is_authenticated and (user.role in ['ADMIN', 'SUPER_ADMIN'] or user.is_superuser)):
            return RolePermission.objects.none()

        role = self.request.query_params.get('role')
        if role:
            return RolePermission.objects.filter(role=role).order_by('id')
        return RolePermission.objects.all().order_by('id')


class ExpoTokenView(views.APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        token = request.data.get('token')
        if token:
            request.user.expo_push_token = token
            request.user.save()
            return Response({'status': 'token saved successfully'})
        return Response({'error': 'Token not provided'}, status=status.HTTP_400_BAD_REQUEST)

