from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.auth import Auth, Identity
from app.carts import Carts
from app.catalogue import Catalogue
from app.groups import Groups
from app.orders import Orders
from app.schemas import (
    Approval,
    CartView,
    CatalogId,
    Credentials,
    DishView,
    EvalProfileInput,
    EvalToken,
    EventView,
    GroupCheckoutRequest,
    GroupCheckoutResponse,
    GroupCreate,
    GroupCreateResponse,
    GroupItemAdd,
    GroupItemUpdate,
    GroupJoin,
    GroupView,
    Menu,
    Mutation,
    OrderView,
    Placement,
    Preferences,
    Preview,
    Problem,
    Profile,
    ProfileUpdate,
    Refresh,
    RestaurantView,
    Search,
    SearchResult,
    SessionTokens,
    Signup,
)

bearer = HTTPBearer(auto_error=False)


def peer(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def routes(
    auth: Auth,
    catalogue: Catalogue,
    carts: Carts,
    orders: Orders,
    groups: Groups | None = None,
) -> APIRouter:
    router = APIRouter(
        prefix="/api",
        responses={
            401: {"model": Problem},
            409: {"model": Problem},
            422: {"model": Problem},
        },
    )

    def identity(
        request: Request,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> Identity:
        is_mutation = request.method != "GET"
        return auth.resolve(
            credentials.credentials if credentials else None,
            rate_operation="rest-mutation" if is_mutation else None,
            rate_limit=60 if is_mutation else None,
        )

    CurrentUser = Annotated[Identity, Depends(identity)]

    @router.post("/auth/signup", status_code=201)
    def signup(data: Signup, request: Request) -> SessionTokens:
        return auth.signup(data, peer(request))

    @router.post("/auth/login")
    def login(data: Credentials, request: Request) -> SessionTokens:
        return auth.login(data, peer(request))

    @router.post("/auth/refresh")
    def refresh(data: Refresh, request: Request) -> SessionTokens:
        return auth.refresh(data.refresh_token, peer(request))

    @router.post("/auth/logout", status_code=204)
    def logout(user: CurrentUser) -> Response:
        auth.logout(user)
        return Response(status_code=204)

    @router.post("/eval/token")
    def eval_token(data: EvalProfileInput, request: Request) -> EvalToken:
        return auth.evaluation(data, peer(request))

    @router.get("/profile")
    def get_profile(user: CurrentUser) -> Profile:
        return auth.get_profile(user)

    @router.put("/profile")
    def update_profile(data: ProfileUpdate, user: CurrentUser) -> Profile:
        return auth.update_profile(user, data)

    @router.get("/profile/preferences")
    def preferences(user: CurrentUser) -> Preferences:
        return orders.preferences(user)

    @router.get("/restaurants")
    def search(filters: Annotated[Search, Query()], user: CurrentUser) -> SearchResult:
        return catalogue.search(user, filters)

    @router.get("/restaurants/{restaurant_id}")
    def restaurant(restaurant_id: CatalogId, user: CurrentUser) -> RestaurantView:
        return catalogue.restaurant(user, restaurant_id)

    @router.get("/restaurants/{restaurant_id}/menu")
    def menu(
        restaurant_id: CatalogId, filters: Annotated[Search, Query()], user: CurrentUser
    ) -> Menu:
        return catalogue.menu(user, restaurant_id, filters)

    @router.get("/dishes/{dish_id}")
    def dish(dish_id: CatalogId, user: CurrentUser) -> DishView:
        return catalogue.dish(user, dish_id)

    @router.get("/cart")
    def view_cart(user: CurrentUser) -> CartView:
        return carts.view(user)

    @router.post("/cart/items")
    def mutate_cart(command: Mutation, user: CurrentUser) -> CartView:
        return carts.mutate(user, command)

    @router.post("/orders/preview")
    def preview(user: CurrentUser) -> Preview:
        return orders.preview(user)

    @router.post("/orders/high-value-approval", status_code=204)
    def approve(data: Approval, user: CurrentUser) -> Response:
        orders.approve(user, data)
        return Response(status_code=204)

    @router.get("/orders")
    def list_orders(
        user: CurrentUser,
        limit: Annotated[int, Query(ge=1, le=50)] = 20,
        offset: Annotated[int, Query(ge=0, le=1000)] = 0,
    ) -> list[OrderView]:
        return orders.list_orders(user, limit=limit, offset=offset)

    @router.post("/orders")
    def place(command: Placement, user: CurrentUser) -> OrderView:
        return orders.place(user, command)

    @router.get("/orders/{order_id}")
    def track(order_id: UUID, user: CurrentUser) -> OrderView:
        return orders.track(user, str(order_id))

    @router.post("/orders/{order_id}/cancel")
    def cancel(order_id: UUID, user: CurrentUser) -> OrderView:
        return orders.cancel(user, str(order_id))

    @router.get("/orders/{order_id}/events")
    def events(
        order_id: UUID,
        user: CurrentUser,
        after: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
    ) -> list[EventView]:
        return orders.events(user, str(order_id), after)

    if groups is not None:

        @router.post("/groups", status_code=201)
        def create_group(data: GroupCreate, user: CurrentUser) -> GroupCreateResponse:
            return groups.create(user, data)

        @router.post("/groups/join")
        def join_group(data: GroupJoin, user: CurrentUser) -> GroupView:
            return groups.join(user, data)

        @router.get("/groups/{group_id}")
        def get_group(group_id: UUID, user: CurrentUser) -> GroupView:
            return groups.get(user, str(group_id))

        @router.post("/groups/{group_id}/items")
        def add_group_item(
            group_id: UUID, data: GroupItemAdd, user: CurrentUser
        ) -> GroupView:
            return groups.add_item(user, str(group_id), data)

        @router.patch("/groups/{group_id}/items/{item_id}")
        def update_group_item(
            group_id: UUID,
            item_id: UUID,
            data: GroupItemUpdate,
            user: CurrentUser,
        ) -> GroupView:
            return groups.update_item(user, str(group_id), str(item_id), data)

        @router.delete("/groups/{group_id}/items/{item_id}")
        def delete_group_item(
            group_id: UUID, item_id: UUID, user: CurrentUser
        ) -> GroupView:
            return groups.delete_item(user, str(group_id), str(item_id))

        @router.post("/groups/{group_id}/leave", status_code=204)
        def leave_group(group_id: UUID, user: CurrentUser) -> Response:
            groups.leave(user, str(group_id))
            return Response(status_code=204)

        @router.post("/groups/{group_id}/cancel")
        def cancel_group(group_id: UUID, user: CurrentUser) -> GroupView:
            return groups.cancel(user, str(group_id))

        @router.post("/groups/{group_id}/unlock")
        def unlock_group(group_id: UUID, user: CurrentUser) -> GroupView:
            return groups.unlock(user, str(group_id))

        @router.post("/groups/{group_id}/checkout")
        def checkout_group(
            group_id: UUID, data: GroupCheckoutRequest, user: CurrentUser
        ) -> GroupCheckoutResponse:
            return groups.checkout(user, str(group_id), data)

    return router
