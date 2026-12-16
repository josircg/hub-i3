from rest_framework.permissions import BasePermission


class PasswordResetOrStaffResendActivation(BasePermission):
    """Permission for the djoser ``password_reset`` slot, which djoser shares between two actions.

    ``reset_password`` stays public (it is how a visitor asks for a new password). ``resend_activation`` sends the
    activation e-mail to any address of an inactive account, so only staff may call it: a visitor must not be able to
    trigger e-mails to third parties.
    """

    def has_permission(self, request, view):
        if getattr(view, 'action', None) == 'resend_activation':
            return bool(request.user and request.user.is_authenticated and request.user.is_staff)
        return True
