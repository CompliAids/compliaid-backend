from django.urls import include, path

urlpatterns = [path("", include("backend.urls"))]

handler404 = "backend.views.not_found"
handler400 = "backend.views.bad_request"
