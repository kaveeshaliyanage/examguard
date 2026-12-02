package com.examguard.web;

import com.examguard.account.AccountSecurityService;
import com.examguard.dto.AuthDtos.ChangePasswordRequest;
import com.examguard.dto.AuthDtos.ForgotPasswordRequest;
import com.examguard.dto.AuthDtos.LoginRequest;
import com.examguard.dto.AuthDtos.LoginResponse;
import com.examguard.dto.AuthDtos.ResetPasswordRequest;
import com.examguard.dto.CommonDtos.UserView;
import com.examguard.security.ClientAddressResolver;
import com.examguard.service.AuthService;
import com.examguard.service.AuthSessionService;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/auth")
public class AuthController {

    private final AuthService authService;
    private final AuthSessionService authSessionService;
    private final AccountSecurityService accountSecurityService;
    private final ClientAddressResolver clientAddressResolver;

    public AuthController(AuthService authService, AuthSessionService authSessionService,
                          AccountSecurityService accountSecurityService,
                          ClientAddressResolver clientAddressResolver) {
        this.authService = authService;
        this.authSessionService = authSessionService;
        this.accountSecurityService = accountSecurityService;
        this.clientAddressResolver = clientAddressResolver;
    }

    @PostMapping("/login")
    public LoginResponse login(@Valid @RequestBody LoginRequest request, HttpServletRequest http) {
        return authService.login(request, clientAddressResolver.resolve(http));
    }

    @GetMapping("/me")
    public UserView me(Authentication authentication) {
        return authService.me(authentication);
    }

    @PostMapping("/logout")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void logout(Authentication authentication) {
        authSessionService.logout(authentication);
    }

    @PostMapping("/logout-all")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void logoutAll(Authentication authentication) {
        authSessionService.logoutAll(authentication);
    }

    @PostMapping("/change-password")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void changePassword(Authentication authentication,
                               @Valid @RequestBody ChangePasswordRequest request) {
        accountSecurityService.changePassword(authentication, request);
    }

    @PostMapping("/forgot-password")
    @ResponseStatus(HttpStatus.ACCEPTED)
    public void forgotPassword(@Valid @RequestBody ForgotPasswordRequest request, HttpServletRequest http) {
        accountSecurityService.requestReset(request, clientAddressResolver.resolve(http));
    }

    @PostMapping("/reset-password")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void resetPassword(@Valid @RequestBody ResetPasswordRequest request, HttpServletRequest http) {
        accountSecurityService.resetPassword(request, clientAddressResolver.resolve(http));
    }
}
