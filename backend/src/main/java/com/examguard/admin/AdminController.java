package com.examguard.admin;

import com.examguard.admin.AdminDtos.AdminUserView;
import com.examguard.admin.AdminDtos.ChangeRoleRequest;
import com.examguard.admin.AdminDtos.CreateUserRequest;
import jakarta.validation.Valid;
import org.springframework.http.HttpStatus;
import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.ResponseStatus;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

@RestController
@RequestMapping("/api/admin/users")
public class AdminController {

    private final AdminService adminService;

    public AdminController(AdminService adminService) {
        this.adminService = adminService;
    }

    @GetMapping
    public List<AdminUserView> list(Authentication authentication) {
        return adminService.listUsers(authentication);
    }

    @PostMapping
    @ResponseStatus(HttpStatus.CREATED)
    public AdminUserView create(Authentication authentication, @Valid @RequestBody CreateUserRequest request) {
        return adminService.createUser(authentication, request);
    }

    @PatchMapping("/{id}/role")
    public AdminUserView changeRole(Authentication authentication, @PathVariable Long id,
                                    @Valid @RequestBody ChangeRoleRequest request) {
        return adminService.changeRole(authentication, id, request);
    }

    @PostMapping("/{id}/disable")
    public AdminUserView disable(Authentication authentication, @PathVariable Long id) {
        return adminService.disableUser(authentication, id);
    }

    @PostMapping("/{id}/enable")
    public AdminUserView enable(Authentication authentication, @PathVariable Long id) {
        return adminService.enableUser(authentication, id);
    }

    @PostMapping("/{id}/force-password-reset")
    @ResponseStatus(HttpStatus.ACCEPTED)
    public void forcePasswordReset(Authentication authentication, @PathVariable Long id) {
        adminService.forcePasswordReset(authentication, id);
    }

    @PostMapping("/{id}/revoke-sessions")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void revokeSessions(Authentication authentication, @PathVariable Long id) {
        adminService.revokeSessions(authentication, id);
    }
}
