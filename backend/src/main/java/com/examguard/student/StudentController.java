package com.examguard.student;

import com.examguard.attempt.AttemptDtos.JoinRequest;
import com.examguard.attempt.AttemptDtos.JoinResponse;
import com.examguard.student.StudentDtos.AuthResponse;
import com.examguard.student.StudentDtos.LoginRequest;
import com.examguard.student.StudentDtos.RegisterRequest;
import com.examguard.student.StudentDtos.StudentAttemptSummary;
import com.examguard.student.StudentDtos.StudentProfile;
import com.examguard.service.AuthSessionService;
import com.examguard.security.ClientAddressResolver;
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

import java.util.List;

@RestController
@RequestMapping("/api/student")
public class StudentController {

    private final StudentService studentService;
    private final AuthSessionService authSessionService;
    private final ClientAddressResolver clientAddressResolver;

    public StudentController(StudentService studentService, AuthSessionService authSessionService,
                             ClientAddressResolver clientAddressResolver) {
        this.studentService = studentService;
        this.authSessionService = authSessionService;
        this.clientAddressResolver = clientAddressResolver;
    }

    @PostMapping("/auth/register")
    @ResponseStatus(HttpStatus.CREATED)
    public AuthResponse register(@Valid @RequestBody RegisterRequest request, HttpServletRequest http) {
        return studentService.register(request, clientAddressResolver.resolve(http));
    }

    @PostMapping("/auth/login")
    public AuthResponse login(@Valid @RequestBody LoginRequest request, HttpServletRequest http) {
        return studentService.login(request, clientAddressResolver.resolve(http));
    }

    @GetMapping("/me")
    public StudentProfile me(Authentication authentication) {
        return studentService.me(authentication);
    }

    @PostMapping("/attempts/join")
    public JoinResponse join(Authentication authentication, @Valid @RequestBody JoinRequest request,
                             HttpServletRequest http) {
        return studentService.join(authentication, request, clientAddressResolver.resolve(http));
    }

    @GetMapping("/attempts")
    public List<StudentAttemptSummary> attempts(Authentication authentication) {
        return studentService.attempts(authentication);
    }

    @PostMapping("/auth/logout")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void logout(Authentication authentication) {
        authSessionService.logout(authentication);
    }

    @PostMapping("/auth/logout-all")
    @ResponseStatus(HttpStatus.NO_CONTENT)
    public void logoutAll(Authentication authentication) {
        authSessionService.logoutAll(authentication);
    }
}
